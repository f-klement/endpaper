# Data model

Every table is declared in `backend/models.py` and reaches the schema through
`Base.metadata`: the entities, one association table (`book_tags`), and one
key/value store for runtime settings (`settings`).

```
      User ──────┬──── added_by ────────► Book ◄──── book_tags ────► Tag
                 │                         │  ▲
                 ├──── UserBook ───────────┤  │
                 │     (read status)       │  │
                 ├──── ReadingProgress ────┤  │
                 │     (where you are)     │  │
                 ├──── Loan ───────────────┤  │
                 │     (to / by)           │  │
                 ├──── Note ───────────────┤  │
                 │     (what you thought)  │  │
                 └──── Quote ──────────────┘  │
                       (what it said)         │
                                              └── active loan = the Loan with returned_at IS NULL

      Collection ◄──── collection_id ───── Book       (one collection, or none)
                                            │
                                            └── instance_id ──► Instance   (the shared description)
                                                                  │
                                                                  └──► Classification, PendingHeading,
                                                                       BookIdentifier, OnlineLink
```

## Tables

**`users`.** `username` is unique and case-sensitive. `password_hash` holds a bcrypt
digest; the plaintext is never stored or returned. `is_admin` is granted to whoever
registers first and is not editable through the API afterwards.

`is_test_account` marks an account an admin created for testing. It decides two things and
nothing else: the account is the only kind `/auth/switch` will issue a session for, and a
directory identity of the same name will not adopt its row (it is renamed aside instead).
A column rather than "`auth_source` is local", because a local account from before a
deployment moved to a directory is also local and belongs to a real person. See
[security.md](security.md) and [decisions.md](decisions.md).

`email` is where a reminder addressed to this member would go. Nullable, and NULL is every
row before it existed: no address means the household mailbox, which is the only mode the
mail sender has, so the column changes nothing until somebody fills a field in. It is
deliberately absent from `UserOut` for the same reason the appearance columns are, and it
is served only by the four routes in `routers/users.py` that exist for it. Who may write
it is not a property of the row but of the deployment: with `LDAP_EMAIL_ATTRIBUTE` or
`PROXY_EMAIL_HEADER` set, the directory owns the value and re-applies it at each sign in
exactly as it re-applies `is_admin`, and the field is read only for everybody including an
admin; unset, a member writes their own and an admin writes anybody's. There is no second
column recording which of those applies, because the answer is a configuration lookup:
`auth_backends.directory_owns_email` is the one place it is decided, and three call sites in
two modules ask it.

`email_verified_at`, `email_verification_source` and `email_verified_by_user_id` say that
**an** address on this account was shown to belong to whoever holds it, and who said so.
They are not a claim about the current value of `email`: the four routes that write that
column touch none of these, so a member who confirmed at registration and later typed a
different address stays confirmed. That is deliberate, because clearing the stamp on an
edit would lock a member out over a typo under a rule that says an unconfirmed account may
do nothing. NULL means unconfirmed, and the sign in boundary refuses such an account **only** where
`accounts_open_to_outsiders` is on: verification applies to deployments where accounts
belong to people outside the household, and to nothing else. **Every path that creates an
account stamps a value**, so the switch gates the accounts made after it and never strands
a member already here; the migration stamped every row that existed as `not_required`, and
a restore does the same **only** for an archive written before the column existed, which it
decides by whether the manifest carries the key at all rather than by reading it: a recent
archive carries an explicit null for exactly the accounts the policy refuses. The provenance is explicit rather than
inferred from which other column is null, for the reason `AuthorityProvenance` gives: an
admin confirming an account is an assertion about a person, and reading one value has to
answer who made it. `email_verified_by_user_id` is set on the `admin` provenance and on no
other; there is no check constraint pairing them, because adding one to `users` forces a
batch rewrite of a table that now carries that self referential foreign key, so
`accounts.record_verification` is the one writer and a test is the enforcement.

`verification_code_hash` and `verification_code_expires_at` hold the live confirmation
code, hashed. One at a time per account, so they are columns for the reason the appearance
columns are: a one to one with no history. A second request replaces the first, which is
what makes "send it again" mean send it again.

`sessions_valid_from` refuses every token issued before it, for **this account alone**.
`SettingKey.TOKEN_EPOCH` is the same idea for the whole library and is what a restore
bumps; this is what lets a password reset end one member's sessions without signing the
household out. Both sides of the comparison carry sub second precision, and a token's `iat`
is written as a non integer for that reason: rounded to whole seconds the rule has a hole in
either direction, and `accounts.session_is_live` says which.

**`password_reset_requests`.** A member asking to be let back in, and what an admin did
about it. One live row per account, enforced by a **partial** unique index over the rows
whose `completed_at` is null: completed rows are the history a member reads back, and there
may be several per account.

**Only one function constructs a row, and it is reached from one unauthenticated route.**
That is the whole of what separates a recovery flow from a back door: an admin approves a
request a member made and has no way to start one. The restore path writes these rows
generically from an archive and is the named exception; it widens nothing, because the same
transaction replaces every password hash in the library. The residual is recorded rather than hidden in
[decisions.md](decisions.md), since the route takes a username anybody may type; what stops
that being quiet is that the row is kept with the approver's name on it and that redeeming
moves `sessions_valid_from`.

`code_hash` is a bcrypt digest of the one time code, and the plaintext exists once, in the
response to the approval. Redeeming clears it and sets `completed_at`. Two check
constraints hold what is true: the three approval columns move together, and a code exists
only on a row somebody approved. `code_hash` is deliberately outside the first of those,
because an approved row with no code is the ordinary spent state.

**`stations`.** A joined device, one row from the code an admin shows to the revocation.
`kind` says which: a `station` scanning as its member, or a `visitor`, the Lectern, the
catalogue terminal for visitors. Pending, it holds a SHA-256 of the one time secret and its
expiry; redeemed, the secret is cleared and `enrolled_at` and `expires_at`, when its pass
ends (30 days for a station, 90 for a Lectern), are set; revoked, `revoked_at` is. Four check
constraints hold it: the secret and its expiry move together, an enrolled row holds no
secret, so a second redemption has nothing to match, `kind` is one of the two, and
`enrolled_at` and `expires_at` are null together. `user_id` is the member a station acts
as, so a Book scanned on it names that person in `added_by_user_id`; a Lectern's is the
admin who joined it, which it never acts as, so that admin's delete cascades to it. `epoch`
is the token epoch the secret was minted under: redemption refuses an old one, and the
admin's list calls an enrolled row `ended` once it is from an earlier epoch or `expires_at`
has passed. `stations.py` is the only writer apart from deleting the member, which cascades,
a restore, which replaces the table, and `auth`, which reads the row on every request a device
makes, so a revocation or a lapse takes effect at once, and stamps `last_seen_at` at most once
a minute; a device seen within two minutes is listed online. `reported_*` and `wedge_seen_at`
are what a station last reported of itself (its browser, its camera count, the USB printers
its browser was granted through WebUSB as a JSON list, when keyboard wedge input last
arrived), shown to the admin and read by no rule.

**`printers`.** A printer an admin declared on a station, since no browser can list one: a
name unique on its station, and what it is loaded with, exactly one of a `paper` size or a
label `stock` named as the label stocks name it. Deleted with its station. `stations.py` is
the only writer apart from that cascade and a restore.

**`print_role_layouts` and `role_holders`.** The print queue's settings. A print role (pickup
slip, spine label, item label, library card) is laid out on exactly one of a `paper` size (a
slip) or a label `stock` (every other role), one row per role once an admin sets it. The
slip's row also names its `slip_format` (one of ten ways of cutting A4, A5 or a thermal
roll, whose paper `paper` stores) and its `slip_layout` (Tail, Flag or Both ends on a strip,
Card on a wider slip), and `automatic` is its switch: on, every pickup filed queues its slip.
`role_holders` names the printers holding a role, several to a role; a holder
must be loaded with the role's layout, and the card role goes only to a printer on a station
whose member is an admin, since a card carries the full card number.

**`print_jobs` and `print_job_items`.** The print queue itself. A job is one role's
`state` (`due`, `claimed` under a five minute `lease_until` by `claimed_by_printer_id`, or
`sent` at `sent_at`), and its items name exactly one pickup, copy or patron each, deleted
with what they name. A claim past its lease reads as due, so another holder takes it. **A
job holds ids, never a document**: a closed pickup's item prints nothing, and a job is
deleted seven days after it was sent or once nothing in it is left to print. `printing.py`
is the only writer apart from the cascades, a restore and the erasure (`patron_data`).

**`device_asks`.** A device asking to be joined, from the ask to its approval or its expiry
ten minutes on; nothing else is kept. `code_hash` is a SHA-256 of the eight character code
the device shows and an admin types; `poll_hash` one of the 256 bit secret the device polls
with. Approving deletes the row and writes a pending `stations` row whose `secret_hash` is
the ask's `poll_hash`, so the code alone redeems nothing and the device redeems as a shown
code does. `kind` is what the device asked to be, which the admin may overrule; `address`
is where it asked from; `epoch` is the token epoch, refused after a restore as a station's
is. No foreign key. `stations.py` is the only writer apart from a restore.

**`validation_callers`.** An EZproxy server an admin allowed to ask the patron validation door.
`name` is unique and is what the admin knows it by; `secret_hash` is a
SHA-256 of the 256 bit secret the server made for it, shown to the admin once; `last_asked_at`
is when it last reached the door with that secret. Removing the row withdraws the caller at
once. No foreign key. `patron_access.py` is the only writer apart from a restore.

`appearance_palette`, `appearance_mode` and `appearance_wallpaper` are the member's own
look, nullable, with NULL meaning "has not chosen" rather than a value. Columns rather than
a `user_preferences` table: it is a one-to-one with no history, and a side table would add a
join to every read plus a row that both shadow-account paths in `auth_backends.py` would
have to remember to create. They are deliberately absent from `UserOut`; see
[theming.md](theming.md).

**`books`.** The catalogue, one row per **object on the shelf** rather than per title.
Everything in it is per copy: `location`, `condition`, `format`, `lending`, `ownership` and
the four purchase columns. What the copy is a copy of is its row of `instances`, named by
`instance_id`, which is not null.

**`instances`.** The description every copy of one title shares: `title`, `isbn`, the work detail
(`subtitle`, `author`, `publisher`, `year`, `description`, `contents_note`, `page_count`, `language`,
`categories`, `google_books_id`, `series_name`, `series_index`), the provenance pair
`record_origin` and `record_modified_here`, and `record_typed_catalogue` beside them. Every surface still reads these as a Book's, so
their paragraphs below stand under `books`: `models.Book` reads and writes each through its
instance, and `models.BOOK_COLUMNS` is the one list of a Book's columns over both tables. The
rules are in *Instances and items*.

`isbn` is nullable, which is deliberate: SQL treats NULLs as distinct, so any number of
manually-added books can coexist without an ISBN. **No index makes it unique**: the add door
refuses an ISBN any Book holds, and the copy button is how a library owns two paperbacks of
one title. See *Copies* below. `added_by_user_id` is nullable so
deleting an account does not cascade away its books.

**A harvested Book has no owner.** `harvest_id` names the `harvests` run that created it,
and `ck_books_harvested_is_nobodys_and_public` lets a row name one only while
`added_by_user_id` is null and `is_private` is false. So a harvested Book is on every
member's shelf and on the public one, and `PATCH /api/books/{id}/privacy` answers **409**
to making it private: an ownerless private row would be seen by nobody. Every other write
sets an adder and no route deletes an account, so a Book with neither an adder nor a harvest
is a row written outside the application; an admin may purge it. `harvest_id` stays with the row
it was written on; a copy made from it is somebody's, and does not inherit it.
`harvested_identifier` is the OAI identifier of the record the harvest created the row from,
and a later harvest of the same repository matches it before the ISBN, so a Book whose title
or author was corrected since is still found rather than created again. It stays with its row
as `harvest_id` does.

Every ISBN is canonicalised to **ISBN-13 on the way in** (`backend/isbn.py`), so the same
book cannot be added twice under its ISBN-10 and ISBN-13 spellings. An ISBN that fails its
check digit is rejected rather than stored: a misread barcode produces an entry that can
never be matched against any metadata source.

`record_origin` and `record_modified_here` are the record's provenance: which catalogue, file
or import it came from, and whether anything here has changed its description since. Two
columns rather than one, because MARC's `040` keeps the original cataloguing agency apart from
the modifying one, and a hand corrected national library record is neither purely theirs nor
purely this library's. Who writes each is on `models.Instance`; both are null on a row older than
them, which every surface shows as unknown. The origin is published, the flag is not.

`record_typed_catalogue` says which typed catalogue (`catalogue_targets`, written by an admin)
the record came from, where `record_origin` is `typed_catalogue`, and is null for every other
origin. Removing that catalogue nulls it and keeps the record, which a member then reads as from
a catalogue since removed. A member sees the catalogue's label, never its address; the public
catalogue names the origin alone, since the label is an admin's own text.

`ownership` records whether a copy is **physically on the shelf**: `owned`, `not_owned` or
`unknown`. It is deliberately **not** the same axis as read status. See below.

**`lost`** is a copy that left the shelf without the library choosing it. Only its own
verbs move it: declaring its loan lost, marking a copy on the shelf lost, and finding it on
the book page or by a desk return scan. An ownership edit, one copy or a selection, answers
409 `lost_by_verb` to setting or clearing it, save withdrawing it. A lost copy is not lent,
labelled or counted available, writes no MARC holding, and is not expected by a stocktake;
the public catalogue still lists it, as it lists a withdrawn one.

**`licensed`** is a vendor's ebook record the library licenses rather than holds, a Book of a
record set. `record_set_id` names the set and `record_set_key` the record's `001`, unique
within the set over every row, trashed ones included, so a record licensed again restores
its old Book. Three constraints hold the shape: both columns or neither
(`ck_books_record_set_keyed`); a Book is licensed exactly when it names a set
(`ck_books_licensed_is_a_sets`); and a set Book has no adder, is not private, and belongs to
no harvest and no import batch (`ck_books_record_set_is_nobodys`). An ownership edit, one
copy or a selection, answers 409 `licensed_by_load` to setting or clearing it, and a new Book
cannot arrive licensed (422): only a set's load makes one. A licensed Book is never lent (409 `licensed` at every lending door), never
resolved by a desk scan, labelled, counted in stock or expected by a stocktake.
**A set Book never shares an instance** (owner, Q330): a vendor update rewrites its
description, so adding a copy of it or merging it answers 409 `record_set_book`, it carries no
lending store file (409 `record_set_book`), and no import, add or duplicate report matches it,
so the library's own paperback under a print ISBN the vendor's `020` lists is a Book of its own.

`lending` records whether the library will lend the copy: `happy`, `in_use` or `never`,
and null while nobody has been asked. A third axis again, and not a fact about right now:
see *Three axes, not one* below.

Four columns are filled on demand from Google Books: `page_count`, `language`, `categories`
and `google_books_id`. Three of them are empty otherwise. `categories` is the exception:
`POST /api/books` accepts a list of subjects and writes the column directly, so it may hold
whatever a client asserted rather than only what a catalogue supplied. Nothing is minted from
it either way, and it is not the Tag system: see the three layer table under `classifications`
below.

`categories` is stored as one delimited string because SQLite has no array type, and served
as a list.
**The delimiter is a semicolon, not a comma**, and that is load bearing: Google's own
category names contain commas ("Fiction, general"). `backend/categories.py` is the only
place on the server that knows this: the separator, the codec, the count and width bounds,
and what each producer does with a subject the column cannot hold.

**A third place knows it, and it is in the browser.** `BookCreate` refuses an entry
carrying the delimiter, and a `field_validator` raising refuses the whole request, so a
subject with a semicolon in it costs a member the book rather than the subject. The file
readers emit subjects a stranger's file wrote, so `frontend/src/lib/bookRequest.ts` drops
such an entry before the request is built. It is a literal there, and the residue is
stated at that site: the schema carries no `pattern` for the field, so nothing recomputes
the character the way the width and the count are recomputed.

**That residue is closed by behaviour rather than by spelling.**
`conformance/cases/subject.json` carries two entries with the delimiter in them, one
spaced and one bare, and records that the browser drops and the server refuses. Both
runners read the file, so either side ceasing to refuse it is a failing test. What the
cases cannot see is the server's constant changing value while the browser's literal does
not, except through the behaviour on the bare character, which reddens on the server side
first. A `pattern` on the field would close that too and costs a schema regeneration.

**`tags`.** 105 rows seeded at startup from `PREDEFINED_TAGS` in `main.py`, in three
categories: `type` (10), `genre` (88) and `age` (7), plus a fourth category, `custom`, for
tags a library invents for itself. Seeding is by name, so a predefined tag deleted by
hand comes back on the next restart, and renaming one means a migration rather than an
edit to the list: `seed_tags()` would otherwise leave the old row and insert a second
beside it.

**`tags.key` is what a translated name is looked up by**, and it is nullable. A seeded row
carries the `TagKey` naming which curated tag it is; a tag the library invented has none,
and neither has a seeded row somebody renamed, because migration `c1f8a7e3d240` keyed only
the rows whose name still matched the English seed name exactly. So a null key means "this
row is theirs" and both cases fall back to the name as typed. `name` holds the **English**
name and nothing else translates it in the database: the German names live in
`frontend/src/i18n/tagNames.ts`, typed `Record<TagKey, string>` against the generated
client, so a seeded tag with no German name fails the frontend build the way a missing
message in `de.ts` does. Matching never reads it: `ddc.tag_names` projects a classification
number onto an English seed name, and the suggestion travels as a tag id. The cost of that,
which predates the key and is not closed by it: a household that renamed **Computing** gets
no tag suggested for DDC 004, silently, because the projection looks up a name.

Two derived columns on this table are recomputed after a restore rather than trusted from
the archive, in `backup._repair_seeded_tags`: `is_predefined`, and `key` by the migration's
rule. An archive taken before either existed carries neither, and a restored library would
otherwise read as one that had renamed its entire vocabulary.

The list is long on purpose. A curated vocabulary that does not contain the genre somebody
wants is a vocabulary they work around, so the picker groups by category and starts each
group collapsed rather than trimming the list to what fits on a screen.

**`book_tags`.** Many-to-many. Both foreign keys are `ON DELETE CASCADE`, so removing a
book drops its tag links without touching the tags themselves. That cascade did nothing
until `PRAGMA foreign_keys` was turned on: it is off by default in SQLite, which made every
`ForeignKey` in `models.py` a comment. See *Connection settings* below.

**`collections`.** Named parts of the shelf, pointed at by `books.collection_id`. One per
book or none. Filing changes nothing about who can see a book, except onto a collection marked
`restricted`, which only admins see. Which collections a member is told about is decided by
that mark and by the books in them. See *Collections* below.

**`user_books`.** Per-person read status, rating, reading dates (`unread` / `want_to_read` /
`reading` / `read` / `did_not_finish`) and the "ask me about this book" flag. This is the table
that makes "read" a property of *a person and a book*, not of a book. A row only appears
once someone sets a status, so **absence means `unread`**. Every query filtering on status
has to treat a missing row as unread, and the API fills in `"unread"` when building
`my_status`. Setting anything on a book with no row creates one, which is why the discuss
endpoint reads like the status and rating ones.

**Cover images are files** under `data/covers/<instance id>.<ext>`, not a column. `cover_url` is
the pointer a client renders, held by the instance: for a cover this app holds it is stored as
`/covers/<instance id>.<ext>` and every item shows it as `/covers/<book id>.<ext>` (owner, Q225),
so no URL names an instance, and the route resolves the item through `Shelf` before it serves
its instance's file. For a book whose download failed it is the remote URL. A held URL is never
a member's input: a create refuses one and an enrichment ignores one. A cover a member replaced carries a `?v=` version, because
the file keeps its name and a browser keeps an image for a week. `docs/decisions.md` records why that rather than a BLOB,
with the measurements, and what it costs.

The cost, in one line so it is not rediscovered: **a row delete does not delete a file.**
The file goes when its instance does, with the last item that holds it, and a merge writes the
cover it keeps under the keeper's instance; nothing decides whether a cover exists by reading
`cover_url`. The column and the directory can drift, so the filesystem is the authority.

**`classifications`.** What a published scheme says a book is about: a scheme, a number
and the caption that scheme gave the number, as three columns rather than the one string
`"004 Informatik"` a catalogue hands over. That string cannot be sorted, cannot be matched
across languages and does not say which scheme it came from.

**Tags, `books.categories` and this are one store with three jobs, not three vocabularies.**
The difference is provenance. A tag is this library's own word. A category is uncontrolled free
text somebody else supplied, whether a catalogue or a client asserting it at create time. A row
here is somebody at a national library placing the book in a published schedule, and only that
one means anything to another institution.

| Layer | What it is |
|---|---|
| `tags` | this library's own language, curated or invented |
| `books.categories` | uncontrolled free text, from a catalogue or asserted on create |
| `classifications` | an assertion from a published scheme |

**A client may assert the middle layer and nothing is minted from it.** `POST /api/books`
accepts a list of subjects; no tag is created and no existing tag is matched. The uncontrolled
layer stays uncontrolled, which is the whole reason it is separate from `tags`.

**Four schemes, and `number` means the same thing in three of them.** DDC and LCC are shelf
orders; GND is the German national subject authority file, and what the column holds for it
is the authority record number (`gnd`, `4203576-4`, `Schatz`). What those three share is the
job the column does: the identifier is stable and the caption is whatever the supplying
record wrote. That was measured across languages for Dewey; for GND the DNB is the only
supplier here, so every caption is German today. What differs is that a Dewey number also
sorts and a GND number does not. `sort=ddc` and `sort=lcc` are what read that difference:
each orders a shelf under its own scheme's filing rule, and there is no equivalent for
GND or LCSH, which are subject vocabularies with no order to offer.

**`classification_schemes`.** One row per scheme a heading may quote, keyed on the code
`classifications.scheme` carries (migration `8cfb39d1d900`), with a name and the filing rule
its numbers file under: `dewey`, `lcc` or `generic`, the names Koha gives them.
`fk_classifications_scheme` holds every heading to a row, so a library may catalogue under a
scheme of its own, the Regensburger Verbundklassifikation say, without a release. A member's
post naming a code with no row is refused with a 422, as it was while the scheme was an enum;
a record's heading under one is dropped and logged.

The four above are seeded and locked: no rename, no new rule, no delete, because readers
produce them, `sort=ddc` and `sort=lcc` order by two of them and the MARC export writes
fields for them. A library's own scheme may be renamed, and deleted only while no heading
quotes it: the refusal names how many books still do, counted over the books the admin can
see and their trash, and says it is that count. **Its rule is fixed when it is defined**, because every stored
`sort_key` was computed under it; a different rule means deleting the unused scheme and
defining it again. Authority schemes (`author_identifiers.scheme`) stay an enum: an identifier there
is only ever written by a reader, so a scheme without one would be a row that lies.

**`vocabulary_copies` and `vocabulary_labels`.** The local copy of each declared subject
vocabulary, GND subjects and LCSH (migration `ae3dd7d65835`). `vocabulary_labels` holds a row
per label: the scheme, the `generation` (which load wrote it), the entry's `identifier` in
the form an import stores, the `label`, and whether it is the `preferred` one; the others
are the entry's variants. `vocabulary_copies` holds a row per scheme naming its current
generation, the entry count, when this application fetched it and the source's own release
date.

**Both are in the library's database rather than a file beside it**, so the copy rides the
backup, the export and the restore with everything else, at the cost of making each of
those larger by the vocabularies' size. **A load never edits the copy in use**: it writes
the next generation beside it in short transactions, then one commit points
`vocabulary_copies` at it and the old generation is deleted. Until that commit every lookup
reads the previous copy, and a load that fails leaves it answering. A vocabulary whose
licence permits no copy has no row in either. `backend/vocabulary_copy.py` is the only
writer outside a restore, which refuses while a load runs, and an admin starts a load under `/api/settings/vocabularies`.

**A heading also records what it was asserting** (migration `a1e7c93b60df`). `kind` holds
`content` or `carrier`, read from the record's MARC `$2`, or nothing at all. The German national
library writes a content type and a carrier type into the same subject fields as a subject,
each with a `(DE-588)` number on it, so without `kind` `Hochschulschrift` and `CD-ROM` would
read as assertions about what a book is about. A carrier is the physical form of the thing.

**A column rather than two more schemes**, because `$2 gnd`, `$2 gnd-content` and
`$2 gnd-carrier` all name the GND: the number means the same thing and resolves at the same
address under all three, so the code says what the record was doing with it and not which
file it is in. Moving those rows into a scheme of their own would also change the key the
unique index is on, so the next enrichment of a book that carries one would deposit the
concept a second time.

**Null means the record never said**, which is every row written before that revision, every
Dewey number and every LCSH heading. `classifications.kind_of` is the one place that reads a
null as a subject, and `ck_classifications_kind` permits `content`, `carrier` and the null
only: the word `subject` is not a value the column holds, because that state **is** the
null. The null is kept rather than defaulted because it is what lets a later record fill one
in; the migration says why nothing can correct a stored row from stored data.

**The shelf position is stored, not computed** (migration `f1c30ab27d84`).
`classifications.sort_key` holds what the scheme's filing rule returned for that number,
written by `models._file_the_numbers` as the row is flushed, under the rule the scheme's row
names, and derived again in `backup.restore`, which inserts through Core and fires no hook. It is the
column a shelf order reads. Koha stores the same thing under the name `cn_sort`.

The key is not the number: a Library of Congress key pads its three parts, so `Q1` files as
thirteen characters, which is why the column is wider than `number` rather than the same
size. The column exists so the rule is not written a second time as SQL and rebuilt per row
on every listing.

**So a change to a filing rule is a change to stored data.** Nothing recomputes the column
on read, deliberately, so editing a rule in `filing.py` needs a revision that recomputes it;
without one the library stays filed under the rule it was written with, and nothing says so.

**LCSH is the exception and is stored as one.** The Library of Congress supplies no
identifier for a subject heading: no `valueURI` on any of 2,280 `<subject>` elements across
900 live records, measured 2026-08-24. The authorised heading string is the access point, so
it goes in `number` and `label` stays empty, because putting the same words in both would
state one fact twice. What that costs is worth knowing: a heading the Library of Congress
later revises (`Afro-Americans` became `African Americans`) changes this scheme's
identifier, where a GND number survives its own recaptioning. That is also why LCSH sorts
last at the ceiling. A MARC `650 $a` is stored without its closing full stop
(`Subfields.heading_label`), the form a local copy's label and the MODS heading take, and
migration `c2015421927e` put rows stored earlier into it.

| Scheme | Comes from | Caption |
|---|---|---|
| `ddc` | DNB and K10plus MARC 082, Library of Congress MODS, Open Library `dewey_decimal_class` | none, since 2026-08-24 |
| `lcc` | Library of Congress, Open Library `lc_classifications` | none |
| `gnd` | DNB MARC 650, 651, 655, 689 and 600 | the heading text |
| `lcsh` | Library of Congress MODS `<subject authority="lcsh">` | none: the heading **is** the number |

`number` is 120 characters, which is LCSH's doing. A notation never approaches it; an LCSH
heading carries its subdivisions (`Computer software -- Development`), and the longest of
1,559 measured live is 91. A bound of 40 would refuse 399 of them, 25.6%, and exactly the
subdivided ones.

**Open Library's `subjects` are not on this list, and that is the decision rather than an
omission.** They are uncontrolled strings somebody typed (`open_syllabus_project`,
`fiction classics`), so they go to `subjects` with the publisher's own list. Only fields that
name a published scheme reach this table. The same rule keeps out the other 22 authority
values the Library of Congress mixes into one record (`fast`, `lcshac`, `rvm`, `sears` and
the rest): each is a separate authority file, so folding them into `lcsh` would make the
scheme name a lie. Argued in [`decisions.md`](decisions.md).

**A subject heading arrives with the vocabulary the record declared and the identifier
it gave, and neither is stored.** `catalogue.Subject` carries the words, the `$2` code and
the `$0` value, so `Ευρώπη` from the National Library of Greece keeps `nlgaf` and
`urn:nbn:gr:nlg:01-A273635`. What reaches the database is
still the words, in `books.categories`, because `scheme` here is a closed four member enum
and a declared vocabulary is an open set: twelve distinct codes turned up in one day's
sampling of four catalogues, against a MARC source code list holding hundreds. Giving them
a store is a separate change, and mapping one vocabulary onto another is refused outright.

**Nothing reads either field yet, and that is the honest state rather than a step
missing.** The two things that consume a record's subjects, the tag suggestion and the
`categories` string, both take the words alone and would be wrong to do otherwise: showing
one word twice because two vocabularies claim it is a worse page, not a better one. So
the two fields are visible in no response and in no column. They exist so that a later
store can record membership of a list, which nothing can do while nothing records the list.

What they do change is inside the record, where the fold keeps two assertions of one word
apart when they name different vocabularies. `Roemisches Recht` is a `gnd` subject and a
`local` one on the same German record, 15 of 765 live (record, label) pairs are that shape,
and the fold keeps both rather than dropping one as a duplicate. A word one field declared
and another restated undeclared is still one subject, 169 of the same 765, which is what the
German `689` chain does to every heading it was built from. The joined `categories` string is
unchanged either way: it carries each word once, in the order the first record used.

**An author identifier is not one of these.** The DNB writes it in the same `$0`, and
`100 $0` says who wrote the book where every scheme here says what the book is about. It is
deliberately read by nothing: see [decisions.md](decisions.md).

**The number is what gets matched, never the caption.** `004` is Informatik in a German
record and Computing in an English one, so a rule reading the caption matches on the least
portable part of the heading. `backend/ddc.py` projects the number onto the library's tag
vocabulary through the 100 published Dewey divisions. Measured against the DNB over ten
German ISBNs on 2026-08-23: eight carried a DDC heading, and none of the eight captions
matched any of the 105 seeded tag names. Only DDC is projected: a GND number is an
identifier rather than a place in a schedule, so there is no arithmetic that takes
`4203576-4` to a division.

**The projection is a suggestion, and no server path writes a tag from it.** Auto-applying a
machine derived tag turns a curated list into a generated one nobody can later tell apart,
so the ids are returned and the client offers them. The web client offers them **ticked**,
so on an ordinary scan they land unless the member unticks them; which of those two is "a
suggestion" is argued in [decisions.md](decisions.md). See
`serialisation.suggested_tag_ids`.

**At most 8 per book**, counted by both capped writers of the table rather than only by the
request schema (`backup.restore` is the third writer and is deliberately uncapped: it
reinstates a database rather than adding to one; so is the upgrade that moved the headings
onto the instance, which unites the headings of its copies, so an instance may hold more than
8 and then takes no new one until some are removed): they are additive across requests and neither the enrichment apply endpoint
nor the merge carries a rate limiter, and `BookOut.classifications` is on every listing row,
so an inflated book is paid for on every page that contains it. At the ceiling an incoming
heading is dropped rather than a stored one evicted, and **which one survives is decided by
order**: `classifications.bounded_headings` sorts by kind and then by scheme before it slices, so a carrier is
dropped before any subject and a Dewey number outranks a subject
heading, and that is done there rather than in a parser because by then `_merge` has
concatenated the headings of every catalogue whose reader produces one. An
uploaded MARC file produces them too, one record at a time. The order is DDC, LCC, GND, LCSH; the two subject
vocabularies come last because a record supplies several of each and one classification, and
GND comes before LCSH because its number is an identifier that outlives its caption where an
LCSH number is the caption. Re-measured on 2026-08-24, when the subject headings
started arriving: 3.07 headings per record over 85 DNB lookups and 2.9 over 189 records from
four DNB searches, with 1 and 8 records respectively above eight. Both are one catalogue's
figures and this bounds a book several can feed, so neither is headroom for the total.

`number` is a **normalised** notation, not whatever the source sent: every source path goes
through `ddc.notation`, which strips MARC's segmentation prime (`005.13/3` becomes
`005.133`, which is what the DNB stores for the same heading) and refuses anything that is
not a Dewey number. 53 of 463 live K10plus values carry that prime, measured 2026-08-23, so
without the strip an eighth of one catalogue's headings are a second spelling the unique
index cannot collapse.

`label` is null where the source carried the number alone, which is every MARC 082: the
field holds the notation and the printed schedule holds the words. Since the DNB moved to
MARC21 on 2026-08-24 **no source supplies a Dewey caption at all**, where `dc:subject` used
to answer `830 Deutsche Literatur`. A GND heading still arrives captioned, and
`catalogue.Record` still fills a missing caption from any source that has one. A heading
hangs off the **instance**, so every copy of a title reads the same headings. Unique per
instance, scheme and number (`uq_classifications_instance_scheme_number`), so selecting the
same record twice, from one copy or from two, fills nothing in twice; **not** unique on the
number alone, because a book carries a DDC and an LCC at once and often two DDC numbers at
two precisions. `ON DELETE CASCADE` from `instances`: a heading means nothing without the
description it belongs to, and the instance goes with its last item.

**`reading_progress`.** An append-only log of where a member has got to in a book. One
row is one moment somebody recorded a position, and nothing ever updates one. See
*Progress is a log* below.

**`kosync_documents`.** Where one member's KOReader last was in one document: the
position string, the percentage, the device and the server's timestamp, exactly as the last
push left them, so the protocol's GET is answered from this row. Keyed on `(user_id,
document)`, and private to that member by construction. `book_id` is the Book the
document is, null while it waits in the member's inbox, and `SET NULL` when that Book is
purged so the document returns there. Not a log: `reading_progress` is the log, and a push
writes a percent row there only by the rule in `kosync.apply`. The member's sync password
is two columns on `users`, `kosync_key_digest` and `kosync_key_set_at`. The password itself
is stored nowhere; its digest travels in an admin's backup archive with the rest of
`users`, as `password_hash` does. The member's Readium LCP passphrase (experimental) is three
more: `lcp_passphrase_digest`, its SHA 256 in hex, which opens every licence issued under it;
`lcp_passphrase_hint`, which every licence carries in the clear; and `lcp_member_id`, a
random UUID drawn at the first passphrase and kept after, unique, the only name a licence
gives the member. All three travel in the backup.

**`readwise_books`.** Which Book each book in one member's Readwise account is: Readwise's
`user_book_id`, the `title`, `author` and `asin` Readwise gave it, and `book_id`, null while
no Book matches and the book waits on the member's account page. Keyed on `(user_id,
user_book_id)`, private to that member by construction, and `SET NULL` when the Book is
purged, as `kosync_documents` is. How a Book is chosen is `recognition.Source.HIGHLIGHTS`.

**`access_requests`.** A member asking the holder of a digital copy for access, and the
answer. `granted`, `decided_by_user_id` and `decided_at` are null while the request
waits and all set once it is answered, which `ck_access_requests_decision` holds. The status
the API reports is read off them rather than stored. `holder_user_id` is the
book's adder when the request was made, kept when a merge moves the row to another entry,
and never the requester (`ck_access_requests_two_parties`). A table of its own rather than a kind of loan:
`models.AccessRequest` says why.

**`loan_requests`.** A member's lend of a copy on an approval collection, waiting for an
admin. The borrower and `due_at` are as asked, exactly one borrower
(`ck_loan_requests_one_borrower`); the period from `requested_at` to `due_at` is counted
again from the collection, and a null `due_at` takes the borrower's terms then.
`status` is `pending` until an admin approves or declines it or its requester cancels it, and
`decided_by_user_id` and `decided_at` are set exactly when it is not pending
(`ck_loan_requests_decision`). Approving files a `pickups` row naming it, and the loan issues
when the borrower collects the copy, so the row records a decision and no loan of its own.

**`pickups`.** One row per copy put aside for one borrower, so that every loan reader keeps
reading `loans` alone. Exactly one borrower (`ck_pickups_one_borrower`), as a loan request
names one, so the loan its collection issues has the same borrower. `source` is the door
that filed it: `lectern`, `approval` (with `loan_request_id`), `desk`, `hold`, or `patron`, a
signed in patron's own request, which `circulation.may_file` refuses on an expired card or at the
fee block, and otherwise allows one live per title and no more live than the patron's terms'
`max_open_requests` (`circulation.request_limit`, null for none; the default terms start at
five). The patron may withdraw their own
(`lending.cancel_for_patron`). `state` is
`requested`, `fetching` or `ready` while it holds the copy, then `collected` (with
`loan_id`), `cancelled`, `lapsed`, or `not_found` where the fetcher could not find the copy
on its shelf; `closed_at` is set exactly when it is closed
(`ck_pickups_closed`), and a `ready` row carries the `expires_at` it goes back at
(`ck_pickups_ready_until`), fixed when it is made ready from the borrower's terms'
`pickup_hold_days` and moved off closed days. A row that reached the counter (`ready_at`)
and then lapsed or was cancelled is a put back task until `put_back_at` is stamped: by the
fetch inbox's Put back, or when a loan or a new pickup takes the copy, which then needs no
putting back. `code` is the pickup code its slip's second barcode carries: eight random
characters, a letter first and a Luhn mod 32 check (`uq_pickups_code`), naming its patron at
the desk only while the pickup is live. `patron_notified_at` is when the ready notice reached the patron the copy is
put aside for, null until it has, so a failed mail is tried again on the next run.
`lapsing_notified_at` is the same for the reminder sent within the lapsing lead of
`expires_at`, also stamped when the ready mail itself went out inside that lead.
`uq_pickups_one_live_per_book`, a partial unique index over the live states, refuses a
second pickup of a copy. **A copy is in when it has no open loan and no live pickup**, and
`lending.unavailable_on` and its SQL form `lending.out_now` are the
one reading of that: a `ready` row past `expires_at` reads as lapsed before anything stores
it, and the first write that touches it stores `lapsed`. Three readers keep to open loans:
the stocktake, because a held copy never left the library and the walk expects it on its
shelf, and the member's book payload and the desk's copy list, which show a held copy as
not on loan. A copy held for one borrower is refused to another with 409
`held_for_another`, and the desk's checkout of a scan naming several copies offers neither
one held for another nor, when one is held for that patron, any other. A merge that would
hold one copy for two live pickups, or for one while it is on loan, is refused with 409
`held_twice`. A copy with a live pickup is out, so the trash refuses it as it refuses a copy
on loan.

**`holds`.** One row per patron waiting for one title, so it names `instance_id` and no copy:
a hold has none until one comes in. Patrons only; `source` is the door that placed it:
`patron`, `lectern` or `desk`. `state` is `waiting` while it holds a place, then `filled`
(with `pickup_id`), `cancelled` or `expired`; `closed_at` is set exactly when it is closed
(`ck_holds_closed`). `uq_holds_one_waiting_per_patron_title`, a partial unique index over
`waiting`, gives a patron one place per title. **The position is computed, never stored**:
one plus the waiting holds on the title placed earlier, by `placed_at` then `id`
(`lending.positions`). A waiting row past its `not_wanted_after` reads as expired before
anything stores it, and the next write touching the queue stores `expired`. Placing one
where a copy is in files a `requested` pickup on that copy instead; a title with no copy a
pickup may bind takes no queue. The patron's `max_open_requests` counts waiting holds and
live pickups together, and an admin who places one past it is stored in
`over_limit_by_user_id`, on the hold or, where a copy is in, on the pickup. An admin
approving a request for a patron at the limit is never refused and is stored the same way,
on its pickup. A merge moves
the losing title's queue to the survivor, keeping the earlier place where one patron
waited on both. A copy coming back is captured for the first in line (`lending.capture`):
the hold is closed `filled` by an UPDATE that still requires `waiting`, so two copies coming
back at once fill two holds, and a `requested` pickup of source `hold` names its patron. A
suspended hold and one whose patron's card has expired, on the library's date, are skipped
and keep their place. A loan of a copy a hold could bind to a patron waiting for its title
closes their hold `filled` with no pickup, by the lender, so the queue does not put the next
copy aside for a patron who has one.
The retention prune deletes closed holds,
and a waiting one past its `not_wanted_after` by the same period.

**`patron_list_entries`.** A title a patron keeps on their own private list (ticket 886):
`patron_id`, `instance_id` and `added_at`. On the title, as a hold is, so any copy names the
one entry, and `uq_patron_list_entries_patron_instance` keeps it once. **The patron's alone**:
only their own session reads it, and the admin's export for a right of access request lists
it. A patron keeps a title through a copy the public catalogue shows, and both the list and
the export name it only while the catalogue shows a copy of it: an entry whose title turned
private, was trashed or was unpublished is kept unnamed, and is named again once a copy is
public again. A patron is refused a title past `models.PATRON_LIST_MAX` titles shown; the count
and the insert are two statements, so two adds at once can each pass it by one. Stored entries
have no such bound, since those the catalogue hides are not counted.
A merge moves the losing title's entries to the survivor, keeping the earlier where one
patron kept both; a title whose last copy is purged takes its entries by the cascade.

**`refused_requests`.** A card typed at a Lectern asked for a title and nothing was filed
(Q291): `patron_id`, `title` as it read then, `reason` (the code the signed in request's 409
carries for the same refusal) and `refused_at`. **The day, the title and why, and nothing
else**: never which Lectern, never what was typed beyond the title. **The title, not a key
to a Book**, since a refusal is a fact about that day, so the table is a child of no
catalogue table and a merge carries nothing. Only `circulation.refuse_typed_request`
inserts one; a signed in request answers its refusal on the screen and stores none.
The loan retention prunes them as it prunes a closed
hold.

**`patron_messages`.** A mail to a patron that the mail server accepted (ticket 891, owner
Q353): `patron_id`, `kind` and `sent_at`. Every mail to a patron writes one: the five tick
notices (overdue, ready, lapsing, due soon, expiry), the contact changed notice, the change of
address told to the old address, the code confirming a new address, invite and reset codes
(the desk's and a forgotten password's), the password changed notice and the typed card
request mail. A printed overdue notice counts as mail and writes one when an admin marks its
job printed (ticket 876). **Which mail and when, and nothing else**: no address, subject, body or code,
since a body names titles and the staff record that lists the rows is open to every member at
the desk. Only a send that did not fail writes one, selected from `patrons` so a patron erased
while the mail went out logs nothing: the tick's notices in the transaction that stamps their
rows, after the run's last send, and a mail sent after a response in its own session. The
staff record lists the latest and the export every one. The loan retention prunes them,
since an overdue or due soon notice tells of a loan.

**`record_reports`.** A signed in patron's report of a problem with a catalogue record
(ticket 887): `book_id`, the copy they reported from, `patron_id`, `body`, their own words of
1 to 1000 characters, and `reported_at`. Staff read the reports under the Maintain page's
scan field, oldest first, through their Shelf, each naming its patron as the fetch inbox does,
and Done deletes the row (owner, Q357, Q358). **No age prune**: a row lives until Done, the
copy's purge (the key cascades) or the patron's erasure. A merge carries
a report to the surviving copy. The patron's own words, so the export of the patron lists
every report still held.

**`news_items`.** Library news an admin writes (ticket 884): a one line `title` of up to 120
characters, a `body` of up to 2000, `on_lectern`, false by default, and `published_at`, set
once at creation so an edit keeps an item's place. The public catalogue shows the newest ten
behind its publish gate; the Lectern shows the newest ten marked `on_lectern`, in library mode
whether or not the catalogue is published (owner, Q402). No author and no key to any other
table: an item speaks for the library. The archive holds them.

**`purchase_suggestions`.** A signed in patron's suggestion that the library buy a title
(ticket 879, owner Q401): `patron_id`, `title`, `author` and `note` as they typed them, less
invisible characters, with the title and author each one line, `state`
(`suggested`, `accepted`, `ordered` or `declined`), `suggested_at` and `decided_at`, when staff
last set the state. **Never a `Book`**: a title the library does not hold would be a NOT_OWNED
book, which the public catalogue publishes, so the row is a child of no catalogue table and a
merge carries nothing. Taken only in library mode with its own switch on, off by default
(`settings_store.suggestions_are_taken`), and from home alone, never at a Lectern. Staff read the suggested and accepted ones on the
Maintain page, oldest first, each naming its patron as the fetch inbox does, and set any of the
last three states; the patron reads their own with the state on their account. **No age
prune**: a row lives until the patron's erasure, which deletes theirs, and the export of the
patron lists every one.

**`loans`.** One row per lending event. `returned_at IS NULL` identifies the single
active loan; a returned loan is retained as history for as long as the retention period
keeps it, which in a household is for ever (`circulation.retention`, below). Two separate foreign keys
point at `users` (borrower and lender), which is why the relationships declare explicit
`foreign_keys=`. `due_at` is optional, because most library lending has no deadline;
`is_overdue` is **computed per request, never stored**, since a stored flag would be wrong
from the moment the deadline passed until something happened to write to the row.

**Who may issue a loan.** The deployment holding the copy, and no other. The book is in one
house, and the person who hands it over is the one who records it, which gives one writer
per loan: no consensus, no reconciliation, and no window in which two deployments both
issue. That matters because `uq_loans_one_open_per_book` is a cross row invariant rather
than a value, so two issuers is not a conflict a merge rule repairs, it is a book out with
two people at once. `loaned_by_user_id` is that claim, and no route lets a caller supply it:
it is the member this deployment resolved from a session.
`backend/tests/test_house_rules.py::TestOneDeploymentIssuesALoan` pins both halves, the places
that write the table and what the issuer is bound to, and names what it cannot see.

**A restore is the exception and is not a route.** `backup.restore` inserts `loans` from an
archive through Core, so the issuer of a restored loan is whatever the archive holds, which
is the same deliberate unfiltered reach that makes a backup a backup.

`notified_at` is the one piece of state the overdue digest keeps: when the digest last
went out on a channel for this loan, or null if it never has. Stamped only after a delivery
that succeeded, so a failed one retries on the next run. Without it the digest either sends
once and forgets a book that is still out, or repeats the same list every hour.
`patron_notified_at` is the same for the patron's own notice: when a mail about the loan
last reached the patron holding it. Each audience reads and stamps its own column, so a
failure on one never silences the other. `due_soon_notified_at` is when the due soon notice
reached the patron; a renewal after it (`renewed_at`) makes the loan due soon again, once.
`auto_renewal_tried_for` is the due date the automatic renewal last tried the loan at
(ticket 854): a loan is tried once per due date, so a refusal is mailed once, and a renewal,
by itself or by hand, gives it a date not yet tried.

**A borrower need not be a member.** `loaned_to_user_id` is nullable, and
`loaned_to_name` holds a free-text name (120 characters) for somebody with no account: a
neighbour, a colleague, a book club. The whole point of recording a loan is remembering
who has the book, and the people most likely to keep one are exactly those who will never
have a login here. A **patron**, below, is the third kind: `loaned_to_patron_id`. **Exactly
one of the three is set**, or none beside `borrower_anonymised_at`, and that rule has one
spelling in each language: `models.ONE_BORROWER_SQL`, which is the text the CHECK constraint
`ck_loans_one_borrower` is built from, and `models.names_exactly_one_borrower`, which is
what `LoanCreate` applies. In the database rather than in the schema alone, for the same
reason the open-loan rule is an index: a restore and an import both write rows without going
through `LoanCreate`.

The two are clause for clause, and the SQL's two surprises are in the predicate rather than
argued away. **SQLite's `trim()` strips the space character and nothing else**, so a borrower
named with a single tab satisfies the constraint and is stored; and **`length()` counts up to
the first NUL**, so a name whose first non space character is a NUL is empty to SQLite and
the row is refused however many characters follow. The predicate says the same on both,
because its job is to answer what the database will accept. Both were found by sweeping an
alphabet against a real constraint rather than by reading it. Deciding what is fit to store is
`LoanCreate`'s, which strips on Python's whitespace rule before asking, so no route reaches
that row; a restore and an importer do, and those are the writers this constraint exists for.
It is recorded as a known gap rather than closed, because SQL's whitespace is a list of
characters and Python's is a Unicode property, so widening `trim()` to the ASCII four would
close four holes and read as closing a category.

The two are asserted against each other row by row rather than read side by side. That is
what caught the predicate reading an empty string as no name where SQL reads it as a second
borrower, and, once the cases included whitespace that is not a space, the `trim()`
difference above.

`renewals` counts how often the circulation desk has renewed the loan, written by
`lending.renew` alone, so the loan rule's limit is read off the row rather than off a
history that retention may have deleted. `renewed_at` is when it last did, and
`lending.renew` refuses another renewal within `lending.RENEWAL_REPEAT_WINDOW` of it, so two
desks scanning the same copy spend one renewal rather than two.

`lent_past_limit_by_user_id` (nullable, foreign key to `users`) is the admin who lent the loan
past the borrower's loan limit, by sending `acknowledge_limit`, which only an admin may send, from
their own session and never from a station. Null for a loan within the limit. It names the
lender, so erasing the patron leaves it, and it is served to an admin alone.

`in_building` (not null, default false) marks a reading room loan, lent for the day from a
`reading_room` collection and written once at issue. It is kept on the loan rather than read
off the shelf, so marking the shelf open later never makes the loan renewable. Such a loan
is due at the day's closing, never renewed, stamped with no fee rule, left out of the
patron's overdue mail and never moved off a closed day; staff see it overdue after closing.

Lending **from** an external, a book the library has borrowed rather than lent, is
deliberately not a loan. See [decisions.md](decisions.md).

**`staff_actions`.** The staff action log (ticket 890, owners Q404 and Q406): one row per
staff action, or per field it changed, with `at`, who (`by_user_id`), the kind (`action`),
the patron and the loan by plain id with no foreign key, and the `field` with its value
`before` and `after` as text. Logged: a due date typed on an open loan, a return and a
renewal by staff, each naming the loan and never its borrower, so forgetting returned loans
still forgets; a patron registered, edited one by one or in a batch, a card replaced, a
guarantor named or taken away, a registration renewed, an account closed, and an erasure,
with no field; and a setting changed, by its name, with its values only for the default
loan rule and the retention period, or, where its route names no setting, by the request
that changed it (`auth.SettingsAdmin`, which every route writing a setting takes). A
setting is the settings store, the credential key and the catalogue and OPDS server logins it seals, and
the loan and fee terms; the key and a login are logged by the request, never the phrase or
the login. Of the catalogue configuration, the provider list is a setting: resetting it
and picking or dropping a registry catalogue are logged by the request, their detail in
`catalogue_roster_events`. A name, a
contact detail, the card number and a field an admin
defined are logged as changed with no value (`staff_log.WITHHELD`), so an erasure leaves
the patron's rows with no person in them, and it takes the erased id out of every
guarantor row. Not logged: a lend, which the loan row keeps with `loaned_by_user_id`; a
fee, which the fee log keeps; the rest of the catalogue and membership configuration
(patron categories, collections, custom field definitions, vocabularies, a source's fork
and an OPDS server, whose login goes with it when it is moved or removed), the things a rule names rather than a rule; a patron
note, whose row keeps who wrote it and when and
whose free text about the person no log row may hold; and an invite or reset code, whose
row keeps who issued it and whose code is a secret. `staff_log` alone writes it, and
`staff_log.prune` deletes a row after twelve months on the loan retention job's beat,
whatever loan period applies. Not part of a patron's export, since no foreign key ties it
to them.

**`loan_rules`.** What the circulation desk applies to a loan it issues or renews: the
loan period in days (null issues no due date), how many renewals one loan may have, how
many open loans one borrower may hold and how many live requests (null is no limit; every
request door reads the second through `circulation.request_limit`, and `DEFAULT_RULE` names
five), and `pickup_hold_days`, how many days a copy made ready waits on the
counter (7 unless set, `ck_loan_rules_pickup_hold`), read with the limits. One row per key of a patron category and a collection, either null
for the default on that side, held by `uq_loan_rules_one_per_key` over
`coalesce(category_id, 0), coalesce(collection_id, 0)`. A row naming a collection carries
no limits (`ck_loan_rules_shelf_sets_no_limits`): a limit is about the borrower.
`overdue_block_at`, how many overdue loans block a patron from borrowing (ticket 851, null
is off), is a limit too: null on a row naming a collection
(`ck_loan_rules_shelf_sets_no_overdue_block`) and at least 1 (`ck_loan_rules_overdue_block`).
`suspension_days_per_late_day` and `suspension_max_days` (ticket 858, Q394) suspend a late
return instead of charging it: so many days per day late, at most the cap, written as a
`suspension` row of `patron_blocks`. Both or neither (`ck_loan_rules_suspension`), and null
on a row naming a collection (`ck_loan_rules_shelf_sets_no_suspension`).
`auto_renews`, whether the category's loans renew by themselves the day before they fall due
(ticket 854, false by server default), is read from the borrower half alone, like the limits; a
row naming a collection may carry one, and nothing reads it.
`circulation.terms_for` reads the period and renewals from the first row of `(category,
collection)`, `(default, collection)`, `(category, default)`, `(default, default)`, so the
copy's shelf outranks the borrower's category, and the limits from `(category, default)`,
else `(default, default)`; either half falls back to `circulation.DEFAULT_RULE`, so a fresh
database needs no seed. In a household no category and no collection is read. In library
mode members and admins borrow under the category the `member_loan_category` setting names,
else the default, and retiring that category is refused while it is named. Retiring a
category deletes its rows, its cells included; deleting a collection deletes its rows in
the same transaction, since `collection_id` carries a foreign key with no `ondelete`. CHECK
constraints bound each count to what is a typo rather than a policy. Before revision
`f841c5a2d9e7` a null request limit meant five at the patron's door; that revision wrote five on
each such row keyed by no collection, and a restore of a backup taken before it does the same.

How long a returned loan is kept is not a column here but two settings,
`loan_retention` and `loan_retention_confirmed`. A household's default keeps every loan
and a library's is `circulation.LIBRARY_RETENTION_DAYS`, but a default deletes nothing:
pruning starts once an admin has applied a period, and then follows that period. A period
that would delete loans sooner than the one in force is refused until the admin sends back
the count it deletes. The overdue ticker runs the deletion, so `ENABLE_OVERDUE_TICKER=false`
stops it too.

**`circulation_months`.** What deleted loans came to, per item and calendar month: loans
`issued`, renewals made on them (`renewed`) and returns after the due date
(`returned_late`), keyed on `(book_id, year, month)`, the
month being the one the loan was issued in. A loan is counted from the rows `DELETE ...
RETURNING` hands back, the retention prune's or a Book's purge's, in the transaction that
deletes it, so a crash loses neither and a second prune racing the first counts nothing
twice. A merge into a public keeper adds the loser's months into the keeper's; a private
keeper takes none, and a public loser's months stay under its id with its title. An admin
reads the sums at `GET /api/loans/circulation/statistics`; no member or patron route reads
the table.

**Not a loan, and kept for ever.** There is no borrower on it, no patron category and no
day: in a small library a count per day re-identifies a visit, so the month is the finest
grain (owner, 2026-11-23). With no personal data it has no retention of its own.

**No foreign key on `book_id`**, as on `oai_tombstones` and for its reason: the row outlives
the Book, and a key would cascade it away or block the purge. The id stays the item's
because a Book id is never issued twice, and `harvest.wholesale` raises the id counter past
these rows after a restore as it does past a tombstone.

**A private Book's loans are counted nowhere** (owner, 2026-11-23): they are a member's own
lending rather than the library's circulation, so they are deleted at the prune or the purge
and leave no row. `title` is written only when a public Book is purged or folded into a
private one, and names only an item that is gone; a live item is named at read time through
`Shelf.seen_by_the_public`.

**Privacy is judged when a loan is deleted** (owner, 2026-11-23). A loan does not record
whether its Book was private when it was issued, so the prune and the purge read the Book as
it stands. A Book made private counts none of its loans deleted after that, and one made
public counts them. The months it was counted while public stay, in the item list and in the
totals, unnamed: the admin saw those loans when they were made, and the line reads like a
trashed public copy's.

**`tally_months`.** How often one kind of event happened in one calendar month of the
library's zone: a loan issued, renewed or returned, a request decided, a fee charged or a
receipt taken, a patron enrolled, a copy added or withdrawn, a notice sent. Keyed on the
month, the `measure` and the dimensions in force at the event (`restricted`, collection,
format, patron category, borrower kind, door, `detail`, currency), each `0` or `''` where the
event had none, never null, because the key is a primary key and `ON CONFLICT` never matches
one null with another. `value` counts the events and `amount_minor` sums money in the
row's currency. Counted at the event, in its transaction, by `tallies` alone, and summed by
the database, so two desks counting into one month lose nothing.

**No Book, no patron, no member and no day**: a count finer than the month per copy or per
group of patrons re-identifies a visit (owner, Q214 B). **No foreign keys**, as on
`circulation_months`: a collection or category deleted later keeps its history, and
`collection_name` names the collection as it was called at the latest event. **A private
Book's event counts nowhere**; money counts whatever copy it was over, since a receipt has no
one copy to refuse by. A copy on a restricted shelf counts under `restricted`, which a
member's figure leaves out. The months before `statistics_epoch`, a row in `settings`, are
reconstructed once by the revision that made the table. Kept for ever: the rows name nobody.

**`tally_days`.** The same counts per day of the library's zone, library wide: no dimension
but `restricted`, which names nobody and keeps a restricted shelf's events out of a member's
figure. Written beside every `tally_months` row.

**`tally_hours`.** The desk's load: loans, returns, renewals and payments per hour of each
ISO weekday, summed over a month, so a cell is a habit rather than a visit. Keyed on the
year, month, weekday, hour, `measure` and `restricted`.

**`borrower_years`.** That one patron borrowed at least once in one calendar year of the
library's zone, keyed on `(patron_id, year)`, so a year's active borrowers (ISO 2789) outlive
the loans the retention deletes (owner, Q215 B). The one statistics table keyed by a patron,
so it holds no copy, no date and no count. Written by `tallies.count_borrower` at the issue;
a private copy's loan writes nothing. The patron's export carries them, as `borrower_years`.

**`search_terms`.** A catalogue search that found nothing, by the days of the library's zone it
was typed on (owner, Q227 B), keyed on a keyed digest of the folded term (HMAC under
`SECRET_KEY`), so a term is found again without being written down. **The term itself only once
it found nothing on three days within 14 of its first** (owner, Q304 A); before that the row
holds the digest alone, and a digest not promoted in 14 days is deleted, so a name typed into the
wrong box once is gone in two weeks. A kept term lives 90 days from its first day. **No address,
no door, no time of day, and no search narrowed by anything but the term**: a held title searched
under a format it lacks is no demand. At most 500 new digests a day; past that an empty search is
counted and nothing new is kept. Written and pruned by `tallies` alone, on every empty search, on
the hourly ticker and by `POST /api/loans/circulation/prune`. The count of empty searches is
every member's; the terms are an admin's alone.

**`snapshot_months`.** The ledger of month end snapshots: one row per month taken, keyed on
`(year, month)`, with `taken_at` and `reconstructed`. `snapshots.catch_up` reads it, so a
month is taken once even when the hourly ticker and an admin's
`POST /api/statistics/snapshots` race, and a month whose other tables hold no row still reads as
taken rather than missing. `reconstructed` is true when the month was taken over a day after
it ended or after a later month was due: what it records is a later day's state, read back
through the timestamps the rows carry. A first run takes the month just ended alone.

**`stock_months`.** What the library held at one month end, written by `snapshots.py` alone
from `Shelf.of_the_library`, so a member's private Book counts nowhere. No Book and no title:
a row is a count. A **cell** (`cut`) splits every library copy by `restricted`,
`collection_id`, `format`, folded `location_key`, `ownership`, `condition` and purchase
`currency`, carrying `copies`, `priced` and `priced_minor`, and sums over any of them. Titles
do not sum over cells, so two **whole** rows per month carry the owned copies and distinct
`titles`: `held` over every owned copy, for an admin, and `open` without the restricted
shelves, for a member. No foreign keys, as on `circulation_months`: a collection deleted later
keeps its history under `collection_name`. A dimension with no value holds
`snapshots.NONE_ID` or `NONE_CODE`, never null, so the primary key holds one row per cell.

**`register_months`.** Who was on the patron register at one month end, per
`patron_category_id` (`snapshots.NONE_ID` for no category, no foreign key): `registered`,
`valid` (a card unset or valid on the month's last day), `with_account`, `with_email` and
`fee_exempt`. A count over a group, never a patron, and a group is patron data, so only an
admin reads it.

**`hours_months`.** The opening hours one month was scheduled for, from the table in force
when it was taken: `scheduled_minutes`, `open_days` and `closed_days`, dated closures taken
off (`OpeningHours.spans_on`). Written only where an admin entered hours, so no row reads as
no hours entered, never as a month closed throughout.

**`balance_months`.** What patrons owed at one month end, per currency and age band
(`fees.OWED_BANDS`, by days since each fee was charged): `owed_minor` and the `fees` it is
over. Read back from the fee ledger (`fees.outstanding_at`), so a month taken late is exact.
One row per band holding anything owed.

**Kept for ever** (owner, Q228): nothing deletes a row from any of the five, and none
names a person.

**`visit_days` and `visit_months`.** The visits counted at the door (HRS5, owner Q221 B), the
one figure no system here sees: per `day`, typed in or imported from a door counter's file
(`source`), or per `(year, month)` typed in as one total. Written by `visits.py` alone. A
month is counted one way: a month typed in whole holds no day row, and `visits.py` refuses
the second way, so no reader sums a month twice. No row is a day or month nobody counted,
never one nobody came. A library wide count naming nobody; `entered_by_user_id` is the admin
who entered it, set null with their account.

The next three tables are the yearly return's hand entry and the two mappings it sorts the
stock by, each written by `yearly_return.py` alone. Each is library wide and names no patron.

**`annual_figures`.** One value an admin typed per `(year, key)`, `key` a position of the
return, as a whole number in the line's unit (full time equivalents in hundredths), with
`entered_at` and `entered_by_user_id`, set null with the admin's account. It stores no edition
of the form: a year's figures are read under the edition that year files now.

**`dbs_collections`.** Maps a `collection_id` to one DBS print `category`, or to none, with **no
foreign key**, as on `stock_months`, so an earlier year's return still sorts by a collection
deleted since. The mapping form asks only whether a collection is for children, the one category
the 2025 form counts (owner, Q345), and the column keeps all four so a later edition can ask
again. A null `category` is a collection marked not for children. **No row is a collection
nobody has marked**: its print copies and loans leave DBS 24 and 25 partial, and the return names
it, so an admin marks it before filing (owner, Q346).

**`closed_stacks`.** The folded `location_key` of each location marked closed stacks; every
other location is open access.

**`patrons`.** A registered borrower who is not a member: a card number (unique, indexed,
stored upper cased so `a12` and `A12` are one card, the number a person reads off the card and
never the primary key; issued as eleven digits by `patrons.issue_card_number` when an admin
types none, `accession.py` says why that shape; a typed one that reads as a copy's number or
an ISBN is refused, so a scan by shape never takes the card for a copy), a `surname` and
optional `given_names`, each with a stored fold (`surname_folded`, `given_names_folded`:
`models.fold_patron_name`, case and accents, which the searches match, since SQLite folds
ASCII alone in a query), optional contact
details (email, phone, street, house number, postcode, city), an optional `expires_on` and
`enrolled_at`. Ids are never reused, since the OpenAthens pseudonym is a digest of the id:
AUTOINCREMENT on SQLite, and a backup's `highest_issued` mark carries the counter across a
restore. The exceptions are in `docs/security.md`: a patron erased before the upgrade that added
the keyword, and an archive taken before backups carried the mark. **The most sensitive table
here**, a real person's contact details under the GDPR, so four rules bind on it:

| Rule | Where it is held |
|---|---|
| Only an admin reads or writes it, but for the desk | `routers/patrons.py` puts `require_admin` on the register's router, ahead of the lookup, so a member is a 403 for every id, existing or not. The search needs a term and returns at most 50 rows. It is a POST carrying the term in its body, so no request line a proxy or the server logs names a patron. In library mode a member searches at `POST /api/patron-search`, a 404 in a household: the names by contains, folded, read surname first where the term has a comma, and the card only whole or by its last four, never the email; each row the names, the card's last four and its expiry; at most 25 rows and no next page. **So every member reads patron personal data in library mode** (Q231): a member also registers a patron at `POST /api/patron-registrations`, writing the contact details and reading back the names, the whole card number and the expiry alone, with no fee terms; reads a patron's open fees, takes a payment and charges the yearly card fee at its rule's amount (Q267) with no name, card number or reason on any; and reads one patron's staff record at `GET /api/patron-records/{patron_id}`, with no contact detail (Q132), and renews a patron no card fee is charged for there (ticket 877). `docs/security.md` has the table of what each door reads |
| A loan names its patron to an admin alone | `POST /api/loans` with `loaned_to_patron_id` is an admin's, and any member's in library mode; a household member is a 403, checked before the lookup, so a missing id and a real one answer alike. Every loan says `to_patron`, a flag and never the id. An admin's loan also carries `patron`, the names and card number and no contact detail, on the book's loan badge, the loans and overdue pages and a lend or return; every other reader gets null there. `patrons.named_on_loans` is the one lookup, and it reads nothing for a non admin. The overdue digest a channel receives has no reader and names no patron. The admin's patron record lists the patron's open loans, read through the admin's own `Loans.seen_by` |
| It never reaches the public catalogue, not a field and not a count | no public schema has a patron field and no public route joins the table; `tests/test_nothing_private_leaves.py` sweeps every unauthenticated answer with a patron on loan |
| Deletion works whatever the loan history | `patrons.erase`, the one erasure for a single delete and any bulk one: it clears `loaned_to_patron_id` on each of the patron's loans, stamps `borrower_anonymised_at`, then deletes the row. The loan keeps its book and its dates. Every table about a patron is declared once in `patron_data.PATRON_TABLES`, which says whether the erasure deletes or anonymises its rows and how the export carries them, and the backend refuses to start with a table about a patron it does not declare |

The foreign key from `loans` has no `ondelete`, so a delete that skipped `patrons.erase` is
refused rather than leaving a loan pointing at nobody. The admin's backup archive carries the
table like every other; an archive taken before an erasure brings the patron back if
restored, which is the archive's nature rather than a path around the rule. On SQLite,
`secure_delete` (set in `database.py`) zeroes the erased row in its page, so the database file
loses the name at the next checkpoint; the WAL file keeps the old page until later writes
overwrite it. On Postgres the row stays in a dead tuple until vacuum reclaims it.

**`withdrawn_card_numbers`.** A card number given up when its card was replaced
(`POST /api/patrons/{patron_id}/card`) or an edit changed it (`PATCH`), through
`patrons.change_card`: `number`, the primary key, and `withdrawn_at`. **No
patron column**: a bare number is about nobody once nothing links it, so `patrons.erase` has
nothing to delete here, and erasing a patron withdraws nothing. The minter never issues a
withdrawn number, an admin cannot type one onto a patron, and the desk answers one 409
`card_withdrawn` rather than 404, so the counter keeps a lost card.

A patron also carries their fee terms, read only where the record is: `fee_exempt`, the no
fees mark (false unless an admin sets it), and `category_id`, a nullable foreign key to
`patron_categories`, null meaning the uncategorised rules. Both are library mode only: a
household's write drops them and its read answers null.

`expiry_notified_on`, null until the expiry notice goes, is the `expires_on` that notice last
told the patron of, or passed over for want of an address (`notifications.run_expiry_notices`),
so a renewal moving the end makes the new end due a notice of its own. Staff renew a patron
no card fee is charged to in one action (`fees.renew_free`), from 30 days before the end, a
year on from the later of the end and today.

`wants_pickup_mail`, `wants_due_soon_mail` and `wants_expiry_mail`, true by server default, are
which courtesy mails the patron takes: the ready and lapsing pickup mails, the due soon mail and
the expiry notice. Each notice's selection reads its column, so a declined row is never mailed,
stamped or counted as unaddressed, and turned back on, what is still due is told on the next
run. The patron sets them from their own card (`PUT /api/patron/notices`) and an admin on the
record. The overdue notice and the account mails have none.
`wants_auto_renewal`, true by server default, is the patron's opt out of the automatic renewal
(ticket 854, Q393), set in the same two places and read only where their category's terms renew
by themselves.

`forgets_returned_loans`, false by server default, is the patron's "forget my returned loans".
While it is on, `lending.close` takes the patron off each loan at its return and stamps
`borrower_anonymised_at`, as `patrons.erase` does, and turning it on does the same at once to
every loan of theirs already back. The loans stay, with their copy and dates, so the circulation
counts do not move. The patron sets it from their own card and the desk on the record, whether
or not the patron has an account; `lending.set_forgetting` is the one write of it. A fee on a
forgotten loan keeps its `loan_id` while unsettled, so the patron can see what it is for, and
loses it once settled (`lending.forget_settled_fees`), except a replacement whose copy is not yet
found, which the find refunds through its loan. A void that makes a fee owed again after that
leaves it naming no loan.

`preferred_name`, null for none, is the name the patron asks to be called by (ticket 880). The
admin's record, the desk's search rows and the staff record read it beside the registered
names; a card, a slip and a notice carry the registered name alone, and no search matches it.

`guarantor_id`, null for none, names another patron who answers for this one, a child (ticket
885, owner Q403), through `fk_patrons_guarantor_id` with no `ondelete`. The guarantor reads the
child's open loans and open fees at `GET /api/patron/guaranteed`, titled as the child's own card
titles them, and nothing else of the child; pays them at the desk on the child's ledger; and
receives every notice about the child's loans and registration, by mail or on paper, at the
guarantor's own address (`notifications._answering`). A pickup notice goes to the child's own
address where the child has one, else to the guarantor (owner, Q405). The account mails stay the
child's. One level only: a guarantor has no guarantor and a child guarantees nobody
(`patrons.guarantor_refusal`), so no chain or cycle forms; `ck_patrons_not_own_guarantor`
refuses the one a column can see. The rule is checked when an admin writes it, so a restored
archive can carry a chain or a pair; notices still follow one level alone. An admin sets it by
the guarantor's card at `PUT /api/patrons/{patron_id}/guarantor` and clears it by `DELETE`. A
right of access export names the other party without their card number.
`patrons.erase` clears it on the children of an erased guarantor, who keep their loans and fees
and get their notices back; a child's erasure takes the column with the row.

`last_active_at`, `locked_at` and `anonymised_at` are the patron lifecycle's stamps (ticket 875,
owner Q400), each null for none. `last_active_at` is the last loan issued to them or brought
back, or an admin lifting a lock, kept on the row because the loans are pruned long before a
lapse is measured. Once an admin switches the lifecycle on, in library mode, the hourly ticker
(`lifecycle.run`) takes a patron with no loan, sign in or enrolment in the months set to the
deepest stage reached: `locked_at` at 24 months refuses their sign in and ends their sessions
until a loan or `DELETE /api/patrons/{patron_id}/lock` lifts it; `anonymised_at` at 30 months
marks a row `patrons.anonymise` emptied of the person, keeping its category, enrolment and
borrower years; at 36 months `patrons.erase` deletes it. A patron with a loan out or a fee
owing, their own or a child's they answer for, is skipped.

A registration that sends `warn_of_duplicates` is a 409 `possible_duplicate`, with the `count`
found and nothing stored, where `patrons.possible_duplicates` finds a patron of the same folded
surname and given names, or, at the admin's door alone, the same email address in any case;
the member's door matches no address, which would tell a member who uses one. The forms send
it, and send the same body without it to register anyway, so a script registering in bulk is
asked nothing.

**`patron_fields`.** A field an admin defines for every patron's record (ticket 880): `name`
(1 to 40 characters), `name_folded` (its full case folding, unique by
`uq_patron_fields_name_folded`) and `created_at`. At most `models.PATRON_FIELDS_MAX`. Admin
only, as the record is, at `/api/patrons/fields`. **Deleted, never retired**: nothing but its
values names it, and deleting it deletes them.

**`patron_field_values`.** One patron's value of one field: `patron_id`, `field_id` and
`value` (1 to 200 characters, one line), unique per patron and field by
`uq_patron_field_values_patron_field`; a field left empty has no row. The admin writes them with
the record (`extra_fields` on a create or an edit; the member's registration takes none) and
reads them on it, so the export carries them under `record`.

**`patron_categories`.** A label an admin gives a group of patrons, whose one effect is which
overdue rules apply: `name` (1 to 40 characters), `name_folded` (its full case folding,
unique among the rows not retired, by the partial index `uq_patron_categories_current_name`),
`created_at` and `retired_at`. Nothing is seeded and no row is special. **About a person**,
since a library may name one after a concession, so it is admin only and reaches no patron,
public or channel surface. **Retired, never deleted**: `POST
/api/fees/categories/{category_id}/retire` is refused while any patron carries it, and
otherwise supersedes its rules, so the rule history keeps its foreign key and a retired name
may be taken again.

**`fee_rules`.** What a late loan is charged, for one key of `category_id` (nullable, foreign
key to `patron_categories`) and `collection_id` (nullable, **no foreign key**: deleting a
collection supersedes its rules through `fees.collection_gone`). Null on either side is the
default. `amount_minor` per `per` (`day` or `week`) after `grace_days`, at most `cap_minor`
per loan, with `skip_closed_days`; **`amount_minor` null is a free rule**, which charges
nothing and stops the lookup, and carries no period, grace or cap (`ck_fee_rules_shape`,
`ck_fee_rules_per`). Every amount is integer minor units of the library's currency
(`money.py`). **Append only**: a change inserts a row and stamps `superseded_at` on the one
it replaces, and a removal stamps it with no successor; `uq_fee_rules_one_current_per_key`,
over the coalesced key where `superseded_at` is null, holds one current rule per key on both
engines. `created_by_user_id` is provenance, read by nothing. Which rule a loan follows is
`fees.terms_for`: the no fees mark, then the category, then the collection, then the default.

**`card_fee_rules`.** The yearly card fee, for one `category_id` (nullable, foreign key to
`patron_categories`; null is the default). `amount_minor` (1 to `FEE_AMOUNT_MAX_MINOR`,
`ck_card_fee_rules_amount`), **null for a free rule**, which charges nothing and stops the
lookup. Append only as `fee_rules`, one current rule per category
(`uq_card_fee_rules_one_current_per_key`), and a retired category supersedes its card fee
rule too. Which rule a patron follows is `fees.card_fee_rule_for`: the no fees mark, then the
category, then the default.

**`loans.lost_at`** and **`loans.lost_by_user_id`** (both nullable, the second a foreign key
to `users`) mark a loan declared lost. A declare closes the loan by `returned_at`, which
every reader of an open loan already reads, and stamps `lost_at` with the same instant, so
`lost_at` is what tells that close from a return. The overdue fee is frozen at the declare;
nothing accrues after it, since the loan is closed. Finding the copy later leaves the loan
lost. `lending.close_as_lost` is the one writer. **A declare charges the patron the
copy's replacement** and a processing fee beside it (`fees.charge_loss`, under `fees` below).
`ck_loans_lost_is_closed` holds that a lost loan carries its `returned_at`.
**The ticker declares lost automatically** where the `lost_after_days` setting is set (owner,
Q188): every open loan to a patron that many calendar days past due in the library's zone,
not claimed, not in the reading room and of a copy not trashed, 500 a tick, through the same
declare with the computed charge and `lost_by_user_id` null (`circulation.declare_overdue_lost`).

**`loans.claimed_returned_at`** and **`loans.claimed_by_user_id`** (both nullable, the second
a foreign key to `users`) record an admin taking a borrower's word that a loan came back when
nobody found the copy. A claim keeps the loan open: it still counts toward the borrower's open
loans, but it is no longer overdue or chased, and its late days stop at the claim. A return
later, a declare lost or a stocktake that sees the copy charges the late days up to the claim
and no further. Withdrawing the claim clears both columns, so the chase and the late days
resume from the due date. A loan that came back keeps its claim, which is what the patron
record's claim count reads. `lending.claim` and `lending.withdraw_claim` are the writers, and
`ck_loans_whole_claim` holds the pair together.

**`loans.fee_rule_id`** (nullable, foreign key to `fee_rules`, indexed) is the rule a loan to
a patron is charged under, written by `fees.stamp` at issue and again at each renewal, from the
rules, the category and the mark as they stand then. A rule, a category or a mark changed while
a loan is out moves it only at its next renewal. Null for a member, a typed name, a loan made
while fees were not in force, and a no fees patron.

**`fees`.** One charge to one patron: `kind` (`overdue`, `manual`, `card_fee`, `replacement` or
`processing`), `currency`
(the library's when charged), `amount_minor` (1 to `FEE_MAX_MINOR`, `ck_fees_amount`),
`charged_at`. An overdue fee carries `loan_id`, `fee_rule_id`, `late_days` and `charged_days`
and no `reason`; a manual one a `reason` and none of those; a card fee its `card_fee_rule_id`
and the amount that rule charged when it was written, and none of the others
(`ck_fees_kind_columns`). **A replacement and a processing fee are a lost loan's charge**,
written at the declare with its `loan_id` and nothing else of the others: the replacement
carries `replacement_source` (`price`, `default` or `typed`, `ck_fees_replacement_source`),
null on every other kind. The computed amount is the copy's `purchase_price_minor` where it
reads in the library's currency, a price with no currency read as the library's and one its
decimals cannot hold falling through, else the `lost_replacement_minor` setting, else none;
the processing fee is the `lost_processing_minor` setting beside every replacement. The no
fees mark stops both computed amounts and never a typed one. **A found copy cancels its
replacement**: `found_at` is stamped once, what is left settles as `found`, and what was paid
on it, less the refunds not voided, is a refund due, computed by `fees.refund_due` and never stored; the processing and
overdue fees stay owed. A void of a payment on a found replacement settles the part it reopens
as `found` too, so a found copy never owes again. **A card fee settled in full moves `patrons.expires_on`** to a year
after the later of that date and today in the library's zone, a null one read as today, 29
February landing on 28 February, and keeps the prior date and the new one in `extends_from`
and `extended_to`. A void reopening it moves the date back where it still equals
`extended_to`, and clears both. **A void is refused while a later card fee of the patron
moved the date on from this one's `extended_to`**: voided first, it would leave the later
year standing and reopen this fee, so paying it again would sell a third year for two
payments. The later receipt is voided first. One card fee per patron may be unsettled. **Written once and never moved**: `fees.freeze`
writes an overdue fee at a return and before a late loan is renewed, in the same transaction,
and nowhere else: a copy that is out is refused the trash and a merge away (`copy_on_loan`). A rule's cap spans every
overdue fee on one loan, and a fee past `FEE_MAX_MINOR` is written at it. While a late loan is
out, what it would owe is `LoanOut.accruing_minor`, computed per request for an admin and never
stored. `patron_id` names the patron until `patrons.erase` clears it and `loan_id` together and
stamps `anonymised_at` (`ck_fees_one_patron`); the amount stays. The retention prune keeps
every loan a fee names, in the predicate its count reads too, until the fee is settled in
full; a purge of the copy keeps the fee and clears its `loan_id`, and so does a forget once the
fee is settled (`forgets_returned_loans` above). **The fee's currency is fixed
once it is stored**: the settings refuse a new currency while any fee exists.

**What a patron owes is read, never stored**: each fee's amount less its payments on receipts
not voided and its waivers and write offs, summed by `fees.balance`, the one reader.

**`receipts`.** One payment taken at the desk: `patron_id`, `currency`, `total_minor` (1 to
`FEE_MAX_MINOR`, `ck_receipts_total`), `method` (`cash`, `card`, `transfer` or `other`,
`ck_receipts_method`), `request_key` (unique, `uq_receipts_request_key`: the payment form's
UUID, so a payment sent twice is one receipt), `taken_at`, `taken_by_user_id` and `at_station`.
`for_another` marks money another person brought to the desk for the patron, and `payer_name`
(at most `PAYER_NAME_MAX`) names that person only where they asked to be named; a name needs
`for_another`, a patron and a character that is not a space (`ck_receipts_payer`).
**A void is three columns set together or none** (`voided_at`, `voided_by_user_id`,
`void_reason`, `ck_receipts_void`), and a receipt is voided once; nothing else on it changes
but `patron_id` and `payer_name`, which retention and erasure clear together. A voided
receipt's payments count for nothing, so what they paid is owed again; a receipt that paid a
fee no longer naming a patron is never voided, since that would make a debt nobody owes.

**`fee_settlements`.** Append only: one row per fee a settlement touched, never edited or
deleted. `fee_id`, `kind` (`payment`, `waiver`, `write_off` or `found`, `ck_fee_settlements_kind`),
`amount_minor` (`ck_fee_settlements_amount`), `at`, `by_user_id` and `reason`. A payment names
its `receipt_id` and the admin; a waiver carries a reason and the admin; a write off, which
`patrons.erase` writes for what is left, carries neither; a found settlement names who
recorded the find and no reason, since finding the copy is the reason
(`ck_fee_settlements_kind_columns`).
A payment is allocated oldest fee first unless it names its fees, and never past what is owed.

**`refunds`.** Money given back on one fee, a found copy's paid replacement: `patron_id`
beside `anonymised_at` (`ck_refunds_one_patron`), `fee_id`, `currency`, `amount_minor` (1 to
`FEE_MAX_MINOR`, `ck_refunds_amount`), `method` (`ck_refunds_method`), `request_key` (unique,
`uq_refunds_request_key`, as a receipt's), `given_at`, `given_by_user_id` and `at_station`.
**Never more than is due back**, checked as it is written. A void is the receipt's three
columns (`ck_refunds_void`), once; nothing else changes but the patron, which retention and
erasure clear, and no row is deleted. A refund changes no balance. **A receipt is not voided
while a refund gives back what it paid**: judged per fee, the fee's payments left after the
void against its refunds not voided, since which refund gave back which payment is not
recorded. The refund is voided first.

**Retention.** `circulation.prune` calls `fees.anonymise_settled_before` at the loan cutoff,
behind the same confirmation: a fee settled in full, charged before the cutoff and with no
settlement on or after it loses its patron, and a receipt taken before the cutoff loses its
patron once no fee it paid still names one. **A fee keeps its patron while money is due back on
it, however long past the cutoff, until the refund is given**: a lapse would keep the patron's
money with nobody named to give it back. Its lost loan is still pruned at the cutoff. A fee also
keeps its patron while a refund on it was given or voided on or after the cutoff; a refund
loses its patron once its fee no longer names one. The amounts stay. `patrons.erase` writes off what is
left and then anonymises every fee, receipt and refund of the patron.

**`patron_accounts`.** A patron's own sign in, at most one per patron: a username (unique,
stored lower case, a namespace apart from `users.username` with no check across the two), a
bcrypt `password_hash`, `password_set_at` and `password_set_via` (`invite`, `mail`, `desk` or
`self`, shown to the patron so a reset they did not ask for is visible), `created_at`,
`last_sign_in_at` and `due_feed_digest` (unique, null unless the patron opened a due dates
feed: a SHA-256 of the 256 bit secret in the feed's address, unkeyed because no key adds
anything to a secret that long; a new address, a stop, a password change and a reset replace or
clear it). **A table of its own rather than columns on `patrons`**, so a hash is never
one schema field away from the admin's search; a missing row means no account yet. Nobody
registers: a row exists only because an admin invited the patron and the patron redeemed the
code. `patron_access.py` writes it, `patrons.forget_accounts` deletes it, for the desk's close
and inside `patrons.erase`'s transaction alike, and the foreign key has no `ondelete`, so a
delete that skipped it is refused. Off outside library mode, over plain HTTP and under proxy
auth.

**`patron_codes`.** A one time code for a patron, from the desk or asked for at the forgotten
password form: `purpose` (`invite` or `reset`), `delivery` (`mail` or `slip`), `code_digest`
(unique), `issued_by_user_id` (the admin who issued it; null for a reset the patron asked for,
and once that admin is deleted), `created_at`, `expires_at` (seven days from the desk, an hour
for a reset the patron asked for) and `used_at`. **Who asked is read off the lifetime**, never
off `issued_by_user_id`, which a deleted admin nulls. **Only
an HMAC of the normalised code under `SECRET_KEY` is stored**: the code is found without a
username, so it needs an indexed digest, as a station secret does, and keyed because the
archive carries the column and never the key. A changed key ends every live code. The plaintext is served once, in the
response that issues a slip; a mailed code goes to the patron's address and the desk never sees
it. One live code from the desk per patron, the desk's previous unused one deleted when it
issues a new one; a reset the patron asked for deletes nothing, so a stranger who knows the
username cannot end a desk slip, and redeeming any reset marks the patron's other unused codes
used. A code is spent by compare and set on `used_at`. `patron_access.purge` deletes used and
expired codes once `RESET_MAIL_EVERY` has passed since their issue, since the 15 minute quiet
between reset mails reads them. Both tables ride the backup archive.

**`patron_sessions`.** One signed in patron: `account_id` (foreign key, no `ondelete`),
`device_id` (the Lectern it was opened at, null from home; no foreign key, since a revoked
device ends the session by `patron_access`'s check), `started_at`, `last_seen_at` and
`ended_at`. **The row is what makes sign out real**: a patron's token names its row, read on
every request, so a row ended or gone refuses the token at once, wherever a copy of it is.
`patron_access.live_session` ends a session idle 30 minutes or 12 hours old, and a password
change ends every other session of the account. `patrons.forget_accounts` deletes the rows
before the account, and `patron_access.purge` those ended a day ago or a day past the cap. Ids are never reused (AUTOINCREMENT on SQLite), for a station's reason.

**`patron_sign_in_failures`.** Patron sign in guesses counted under a `key`, **in the
database** because the in process limiter forgets on a restart, which an attacker can ask
for. A guess is counted before its password is compared, so guesses in flight together cannot
each pass a check none has counted yet. A `name:<digest>` row, keyed on a SHA 256 digest of the
normalised name so its length is fixed, exists for a name **whether or not an account holds
it**, so a refusal is no roster: `in_a_row` (ten rest the name for 15 minutes), `since_success` (fifty
hold it until a reset, or 30 days) and the `resting_until` and `held_at` they stamp; a success
deletes the row. A `door:<digest>` row counts the validation door's checks on a name the
same way, apart from its sign in's row; it never holds, and each rest doubles the last from 15 minutes up
to a day, read off `since_success`, which a right answer resets. One `deployment` row
counts failures across sign in, the door and refused invite and reset codes in an hourly
window (`window_started_at`, `in_window`), and `window_paged` makes the hundredth page the
admins once. One `reset mails` row counts the forgotten password form's
mails the same way: past the hundredth in its hour none goes, and the admins are paged once. No
foreign key: the key is a name typed at the form, not an account. Only `patron_access.py`
writes it. `patron_access.purge` deletes a row quiet a day that never reached a hold, a door row
that has rested once it is quiet 30 days, and a
hold past 30 days. Both tables ride the backup archive.

**`patron_notes`.** What staff wrote about a patron at the desk (Q133): `patron_id`,
`body` (at most 2000 characters), `written_by_user_id`, `written_at` and `edited_at`, null
until an admin changes the text. Any member in library mode reads and adds them on the staff
record; an admin edits and deletes. **Never on the patron's screen and never secret from
them**: a note about a person is personal data the right of access reaches, so the admin's
export of a patron carries every one, and the field says so where it is typed. Only the staff
record and that export read the table.
It rides the backup archive.

**`patron_blocks`.** A stored block on a patron's borrowing (ticket 851, Q390): `patron_id`,
`kind` (`manual` placed by staff, or `suspension` written at a late return, a late renewal
or a declare lost, `ck_patron_blocks_kind`), `reason` for staff (a suspension's names the
days late and the due date, never the book) and `message` for the patron (at most 500
characters each), `ends_on`, the last day it
holds (null until lifted), `placed_by_user_id` (null for a suspension and once the member is
gone), `placed_at`, and `lifted_at` with `lifted_by_user_id` once staff lift it (Q407). Any
member in library mode places and lifts one on the staff record: a lift ends it at once and
keeps the row; only an admin deletes one. While one holds, every lend to the patron is
refused, and so is every new hold and request, and the hold queue passes them over (Q408).
The overdue count and fee blocks are computed at the lend and never stored. An ended block
stays until an admin removes it or the patron is erased. The patron reads the message at
sign in, never the reason; the admin's export carries both. It rides the backup archive.

**`desk_hold_codes`.** A code a patron's record shows as a QR code, so one phone or station
holds that patron at the desk (Q137): `patron_id`, `code_hash`, `hold_hash` and `expires_at`.
**Two secrets, never one**: `code_hash` is a SHA-256 of the code on the screen, spent once by
the first device to send it, and `hold_hash` one of the 256 bit secret that device gets back
and sends with every scan, null until the code is spent. Both are unique and looked up by
digest. `expires_at` ends an unspent code ten minutes after it was made and a hold ten minutes
after its last scan (Q347). The plaintext code is served once, in the response that mints it.
Minting deletes every row past its end and the patron's unspent code, so only the last code a
record showed can be spent; a spend writes the hold only where none was, so two devices racing
on one code cannot both hold. `desk_holds.py` is the only writer apart from the erasure
and a restore. It rides the backup archive, inert,
since every row has ended long before an archive is restored.

**`notes`.** Free text, attached to a book and authored by a user. `is_private` says
whether it is the author's alone: false, which is every note written through the app, means
visible to whoever can see the book; true, which is what an import writes for a review the
file carried, means visible to its author and to nobody else, an admin included. Authorship
and visibility are two columns because they are two facts, and reading `user_id` as both is
what let an imported review out. [decisions.md](decisions.md) carries the reasoning.

**`quotes`.** A passage copied out of a book: `text`, an optional `page`, and an optional
`note` about it. Three columns rather than one, and each of the three is a decision:

* `text` and `note` are separate because `text` is meant to be a **faithful
  transcription** and `note` is the member's own words. Fold them together and the one
  field in this schema that is supposed to be verbatim is where people write their
  opinions. BookWyrm, which is the best worked example of this feature anywhere, keeps
  them apart for the same reason; BookLogr instead hangs a `quote_page` off its notes
  table, and nothing there can then tell a quote from a note that remembered a page.
* `text` is `String(2000)` where `notes.content` is unbounded `Text`. A quote is an
  excerpt of somebody else's copyrighted words, and 2,000 characters is about one printed
  page. The bound is also the stored-denial-of-service guard, which is why it is in the
  database and not only in `QuoteCreate`. **The width is not what enforces it**: SQLite
  ignores VARCHAR width, measured at 50,000 characters stored in a `String(2000)` column
  through Core, so `ck_quotes_text_bounds` is the rule and it covers `note` too. That
  CHECK bounds both columns **in bytes** as well, at four times the character budget, for
  the reason `digital_references` states below: SQLite's `length()` counts characters only
  up to the first NUL, so on the restore path the character arm alone lets a value carry
  as much as it likes.
* `page` is an integer, bounded 1 to 100,000 by `ck_quotes_page_bounds` as well as by the
  schema, so the list can come back in reading order. The cost is accepted rather than
  worked around: a passage from a roman-numbered preface has no page here and goes in
  unpaged.

A quote hangs off the **book row**, not off its instance, because a page number is a fact
about an edition. It is visible to whoever can see the book, like a **shared** note and
unlike reading progress, and it carries no privacy flag of its own: a quote is a
transcription of the book's words where a note is the member's own. Both choices are argued
in [decisions.md](decisions.md).

**`highlights`.** A passage a member marked on a reading device and their note on it:
`text`, `note`, `chapter`, `page`, `highlighted_at`, and `is_shared`, false by default.
`source` and `source_key` say where it came from and what that source calls it, and are
unique per member, which is what makes every import repeatable. A KOReader row's
`highlighted_at` is the device's wall clock with no zone, the one `DateTime` value that is
not UTC; a Readwise row's is UTC, since Readwise records a zone. Its privacy rule is under
*A highlight carries the second one too*.

**`deleted_highlights`.** A highlight a member deleted on the book page: their `user_id`
and the `source` and `source_key` the row had, unique together, and `deleted_at`. Nothing of
the passage. Every import and every Readwise pull leaves a key listed here deleted, so a
deletion by hand outlasts a sidecar or a Readwise book that still carries the mark. A
KOReader key already names the file by its fingerprint. Not keyed on a Book, so a merge
leaves it alone.

**`book_identifiers`.** What a store, or a Calibre library, calls a book, where that is
not an ISBN: a `scheme`, a `value`, and the instance it hangs off, so every copy carries it. `asin`, `B00J4YQKHY` is one
row; `google_books`, `zyTCAlFPjgYC` is another; `calibre_uuid` carries a Calibre record's
`books.uuid`, which an add matches on.

**Not `instances.isbn`, and that is the whole reason the table exists.** That column is the
importer's match key and the lookup key, and every path into it check digits its input.
Most ASINs are ten characters beginning `B` and pass no such test, so a row carrying one
there matches nothing and corrupts the deduplication for the rows that do. **For a printed
edition Amazon reuses the ISBN-10**, which does check digit: measured on the scan path, 4 of
8 `ASIN`/`AMAZON` values are one. That value is two facts, so `instances.isbn` takes the
canonical ISBN-13 and the row here keeps the token Amazon issued. Two of the four wired
stores are in exactly that position: a Kindle for PC catalogue carries an ASIN on every
entry and no ISBN, 1,032 of 1,032 over two published captures, and a Play Books Takeout
carries a Google Books volume id and no ISBN anywhere.

**A table rather than a nullable column per scheme**, and the case that decides it is
`POST /api/books/merge`: it folds up to 20 rows into one and moves their children across,
so one book really does end up carrying an ASIN and a volume id. The unique key is
`(instance_id, scheme, value)` rather than `(instance_id, scheme)` for the same reason. Two Kindle
entries a member declared the same book are two ASINs, and a key on the scheme alone would
answer that with an `IntegrityError` instead of keeping the fact.

**Not `books.google_books_id` either**, though that column holds the same kind of value.
It records which Google volume this row's *metadata* came from. Only a candidate a Member
picked and a lookup by the book's own volume id (the identifier backfill, or enrichment when
that id found the record, and only where the record carries that id) take one from a
catalogue. A picked candidate with overwrite on retypes it, and so does enrichment with
overwrite on when the book's own volume id found the record. A row here
records which volume a member's own export says they own, which is a claim rather than a
preference.

**An add matches on an ASIN, a Google volume id or a Calibre uuid.** An add carrying one that
a Book the member can see already carries answers 409 rather than making a second Book, so a
Kindle, Play Books or Calibre library imported twice does not double. Only through the shelf:
nothing makes an identifier unique, so a Book the member cannot see answers as no Book. A volume
id is compared as sent, because Google's are case sensitive; an ASIN is upper cased. `BookOut`
carries them, the archive holds them and a merge moves them;
`/duplicates` still groups on a normalised title and author, and the published catalogue
withholds them, because where a household shops is not a fact about the work. A row carries
no member: its visibility is its items' entirely, which is what puts it in
`INSTANCE_CHILDREN`.

**`online_links`.** What a catalogue record says is online about a book: MARC `856`, a
`url`, the record's link text in `label`, and `relation` from the second indicator
(`resource`, `version`, `related`, or null where the record states none). Written only by
the MARC import and written back only by the MARC export; **never fetched**, and never a
member's file reference, which the export never writes. The URL is `http` or `https` with
a host (`custom_fields.web_link`, then `ck_online_links_scheme`), at most eight to an
instance, which every copy reads. A row carries no member, so it is in `INSTANCE_CHILDREN`
and on the published catalogue: it is a fact about the edition as a catalogue record.

**`cover_images`.** Further images of a book beside the shelf cover: the back, the spine, a
dust jacket variant. A row is an id and the file's `extension`; the file is `image_<id>` in
the covers directory, named by the row rather than the book, so a merge carries the row to
the survivor and moves no file. At most seven to a book through the upload. The shelf
cover is the instance's `cover_url`, and choosing an image for the shelf swaps the two. Served
behind the book's read rule and nowhere else: not on a listing, the OPDS feed, the export
or the published catalogue. A row carries no member, so it is in `BOOK_OWNED_TABLES`.

**`pending_headings`.** A heading a harvested record carries, waiting on an admin: the
`harvest_id` of the run that raised it, then `scheme`, `number`, `label` and `kind` as a
`classifications` row has them, and `settled_at`, null while it waits. A harvest raises them
only on a Book the record is, one it created or one keyed by `harvested_identifier`; a Book
matched by ISBN or by author and title gets none. An admin confirms or discards a Book's whole
set (`/api/books/{id}/pending-headings`), and either sets `settled_at` rather than deleting the
row, so the next harvest of the record raises only a heading it newly carries. They hang off
the instance, as the headings they would join do, and at most eight wait on one. `scheme`
has no foreign key, so a suggestion never blocks deleting a scheme; the confirm drops one
whose scheme has gone. A merge leaves a losing instance's to the cascade, and the archive
holds them. A row carries no member, so it is in `INSTANCE_CHILDREN`; it is served to
an admin only, and never on a listing, the export or the published catalogue.

**`digital_references`.** Where a member says one of their book files is: a `root_label`,
a `relative_path` beneath it, and a fingerprint. **Never the file.** Endpaper takes no
custody of a member's book file, so no bytes reach the server on this path and nothing in
a row here has been read, opened or checked by anything.

**The server cannot verify any of it, and the columns are grouped so that shows.** A
client's claim: `root_label`, `relative_path`, `root_confirmed`, `size_bytes`,
`file_modified_at`, `partial_md5`. The server's own clock: `created_at`, `confirmed_at`, `missing_since`.
`confirmed_at` is **when this server was last told the file was there**,
never when anybody looked: the server has no way to notice a file has moved, cannot re-read
it, and cannot tell a real path from a typed one. A name promising freshness would be
believed by every reader after it.

* **The picked directory's own name belongs to `root_label`, and `relative_path` is what
  lies beneath it.** Stated in the contract because nothing on the server can enforce it: a
  browser's `webkitRelativePath` leads with that name, so a client that sends it whole and a
  client that strips it write two rows for one file, which is the doubling the location
  identity exists to prevent. The rule falls out of the one-home rule: the root's name is
  already in `root_label`.
* `root_confirmed` is the column that says which promise the row makes. True means a
  browser gave the path under a directory the member picked, so going and looking is
  something somebody can do. False means the browser gave a bare filename and the root is
  the member's own guess, so the two together may name nothing. Without it the two records
  are identical on disk. **It only rises**: a bare filename report of a location a pick
  corroborated is a weaker look, not evidence the path stopped being one.
* **Staleness is detected by a client and reported, never determined here.** A client that
  looks and finds the file reports it, which fills in a fingerprint the row is missing and
  clears `missing_since`. **A look never replaces a different fingerprint**, whether it
  arrives as a report, a sweep or a merge's repeat, because two members' folders can share a
  root name and a path beneath it; a client that looks and does not find it sets `missing_since`, once. The
  row is then **flagged and never deleted**, because a phone that cannot reach the NAS
  reports every file on the NAS missing and is telling the truth about what it can see.
  Only a member deleting the reference removes it. Koha reaches the same answer from the
  other end: its URL sweep produces a report a cataloguer acts on, with no freshness column
  on the record. **The flag's reader is `GET /api/books/digital-references/missing`**, a
  paginated book query through the shelf, and the one route in this family that is not per
  book. It is scoped by the shelf and by nothing else, which is this table's own rule: a
  reference carries no member, so its visibility is its book's entirely. **A per member view
  would need a reporter column, and there is none by design**: whoever may read a book may
  report a file on it, so the reporter is not the book's adder and scoping by the adder
  would hide a member's own missing files on books somebody else added. What the listing
  discloses is therefore what the per book listing already does, an unverified path on
  somebody's machine, at one request instead of one per book. The sweep half stays where it
  has to be, in a client: the server never sees the file.
* A table rather than columns on `books`, because the same book really is at two paths on
  two machines. MARC 856 is repeatable and Koha's `biblioitems.url` is one column, which is
  the prior art for what a scalar costs.
* `root_label` and `relative_path` are each `String(4094)` and `ck_digital_references_bounds`
  bounds **the pair** at the same number, which is this host's `PATH_MAX` less the NUL and
  one separator. Two layers rather than two numbers: the schema refuses the same inequality,
  and the CHECK is what a restore meets, since `backup.restore` inserts through Core and
  sees no Pydantic model. The CHECK also bounds the pair **in bytes**, at four times that
  number, and without it the character arm does not bind on that path at all: SQLite's
  `length()` counts characters up to the first NUL, so a value carrying one reports a length
  it does not have. The byte arm refuses nothing **NUL free** that the character arm admits,
  and refusing the rest is the whole of its job. Four bytes is UTF-8's widest character, so
  the widest legitimate pair lands exactly on the byte bound rather than under it. `size_bytes` is bounded at `Number.MAX_SAFE_INTEGER`, because the
  producer is a browser and a larger value did not survive the JSON that carried it.
* `uq_digital_references_location` makes the location the identity, so re-importing a folder
  somebody imported last month refreshes those rows instead of doubling them. Across Books
  the report route keeps it, so a location belongs to one Book among those a member can see:
  a new location another Book the member can see holds is refused, and one held only by a
  Book the member cannot see is accepted, so the refusal discloses nothing. A member whose
  own, different file sits at a location a Book they can see already holds can only report it
  onto that Book's row, which is why a look never replaces a fingerprint. Locations two Books
  held before that rule stay as they are, and either Book may re-confirm its own.
* `partial_md5` is KOReader's fingerprint of the file, computed in the browser at the pick,
  and indexed because its reader is a lookup by value across the shelf
  (`POST /api/books/file-holders`). **On the reference, not on the book**: it identifies
  bytes, and one book's copies differ by bytes whenever a tool rewrites the file's metadata.
  `ck_digital_references_partial_md5` holds it to 32 lower case hex digits or null.

A reference carries no member of its own and is visible to exactly whoever can see the
book, like a tag and unlike a note. It is not served on `BookOut`: like notes and quotes it
has its own route, so a listing of 25 books does not load it to render something no listing
shows.

**`digital_copies`.** A file library mode may lend: one per Book, which must be an ebook.
`store_path` is where the file is inside the folder the operator mounts as
`LENDING_STORE_DIR`, stored as the server resolved it, and checked to name an EPUB or PDF
file inside that folder when an admin writes it and again on every read, since a restore
stores it unchecked. **Unlike a reference, the server can read this
file**; it keeps no copy of it.

* `rights_basis` is why it may be lent: `public_domain`, `open_licence`, `own_work` or
  `licensed`. Null records the file and leaves it **not lendable**.
* `licence_id` is an open licence's SPDX id, present exactly when the basis is
  `open_licence`. `copies_held` is how many copies a licence grants, present exactly when
  the basis is `licensed`, and at least 1.
* `attested_by_user_id` and `attested_at` record the admin who set the basis and when,
  present exactly when there is a basis. A deleted account leaves the date.
* `lcp_content_id` is the Readium LCP content the file's encryption is held under
  (experimental), asked of the License Server before it is stored. Unique, and only on a file
  with a basis; a changed `store_path` or a withdrawn basis clears it.

`ck_digital_copies_basis` holds those pairings for a restore, which runs no schema. How
many may borrow at once follows the basis: no limit for the first three, `copies_held` for
a licensed file. Like a reference it carries no member of its own and is visible to
whoever can see the Book. A merge keeps the keeper's file, else the lowest id loser's, and
carries none onto a Book that is not a public ebook: the file goes with its loser.

**`digital_loans`.** A member's loan of a Book's file, library mode only: `borrower_user_id`,
`started_at`, `ends_at` and an early `given_back_at`. A loan is **active** while it is not
returned and `ends_at` is still ahead, read against the clock, so a loan expires at its end
with nothing run and no column saying so. `ends_at` is `started_at` plus the
`digital_loan_days` setting (14 by default); a running loan keeps its end when the setting
changes. No fee, renewal or overdue reminder applies. `mark` is 16 random hex digits,
unique, the one thing the delivered file carries; only this row ties it to a member.
`downloads` counts the download link's uses, at most three, by one conditional `UPDATE` so
two requests cannot both take the last (`ck_digital_loans_downloads` keeps it non negative).
`lcp_licence_id` and `lcp_licence` are the Readium LCP licence issued for the loan
(experimental), its id, unique, and the document as the License Server signed it. Written
together at the first fetch by one conditional `UPDATE`, where the loan holds none and is
active, so a loan keeps one licence whatever races. `lcp_licence_closed_at` is when the
licence was known closed at the server, revoked by Endpaper or read there as returned,
revoked, cancelled, expired or unknown; until then the hourly poll reads its status, and
after, never. A file loan does not renew: a licence open past its loan's end is revoked, and
one given up at the server ends its active loan.

* How many active loans a file holds at once is its basis's concurrency, above, and one
  member holds at most one of it. The borrow counts after its own insert under the Book's
  hold (`database.hold_book_ceilings`), so concurrent borrowers stay inside the limit.
* Book owned and member owned: listed from the Shelf first, then a member reads their own
  loans and an admin every loan on a Book the admin may see.
* A merge moves every loan to the keeper; a purge takes them with the Book.
  `ck_digital_loans_period` holds `ends_at` after `started_at` and a return not before it.
* Trashing the Book, withdrawing its file or clearing the file's basis ends every active loan
  of it then, stamped in `given_back_at` as an early return is: a restore brings none back.
* The returned loans retention (`loan_retention`, above) deletes the file loans that ended
  before its cutoff in the same prune, and counts them in the figure the admin confirms. They
  add nothing to `circulation_months`.

**`lcp_surplus_licences`.** A Readium LCP licence issued for a loan that kept another, whose
revoke failed (experimental): `digital_loan_id` and the `licence_id`, unique. The hourly poll
revokes it and deletes the row; the row goes with its loan too.

**`oai_tombstones`.** A Book that an OAI-PMH harvester could once see and no longer can:
its `book_id` and the `datestamp` it left at, and nothing else, so a deleted header carries
no more than an id that was once public. No foreign key, because the Book may be gone; ids
are never issued twice, a restore included, so the id never comes to name another Book.
Written only by `backend/harvest.py`, which also keeps `books.oai_datestamp`, the time a
published record last changed, a child row included. A Book that was never public never
gets a row, and neither does one that left before the provider first answered a request
(the `oai_first_served` setting). See [security.md](security.md#oai-pmh).

**`harvests`.** One row per run of the OAI-PMH harvester, the import that reads another
repository: its `base_url`, `set_spec` and `metadata_prefix`, the admin who started it
(`run_by_user_id`, nullable like every adder), `started_at`, `finished_at` (null while it
runs) and two counts, `records_seen` and `records_added`. A run also keeps the format it
read (`metadata_format`, null on a row from before the column) and, when a cap, the deadline
or a busy repository cut it short, where it stopped: `resume_token`, the token that asks for
the page it stopped in or before (null for the first request), and `resume_skip`, the records
of that page it had read, null on a run read to the end. A run that carried on from one cut
short names it in `continues_harvest_id`, with no foreign key, because a restore inserts this
table's rows in no particular order; see [decisions.md](decisions.md), *A truncated harvest
carries on as a new run*. It stands where an owner would on each Book it created
(`books.harvest_id`), because an account standing there would be
adopted, with its Books, by any proxy or LDAP identity of the same name. Not the
`oai_tombstones` above, which belong to this server's own provider. The repository is a
setting, `oai_harvest_base_url`, beside its switch `oai_harvest_enabled`: refused on
without an address (**409**), and admitted at a household address over http or https,
so it is the one setting that makes the server connect where a person typed.

**`import_batches`.** One row per CSV or MARC file import that created Books (ticket 868):
its `origin` (`csv_import` or `marc_import`), the member who ran it (`run_by_user_id`,
nullable like every adder), `started_at` and `books_added`, the count at its commit. Each
Book the import created names it in `books.import_batch_id`; a Book it only matched does not,
so trashing the batch (`DELETE /api/books/import-batches/{id}`, admin only) never throws away a
record that was here before the import. The row is written with the first Book created, so an
import that only matched leaves none. A merge keeps the survivor's stamp only when every Book folded
into it shares it, and clears it otherwise, for the same reason. A copy made from a stamped Book
does not inherit the stamp. A harvest is not a batch: its `harvests` row already is one. The archive holds them.

**`record_sets`.** One row per vendor's named set of licensed ebook records (ticket 896): its
`name`, unique case insensitively on a stored `name_folded` as a collection's is, the `vendor`
as free text, a `public_note` the public record shows beside the links, who made it
(`created_by_user_id`) and `created_at`. Three switches, each off by default: `published`
shows the set's Books in the public catalogue, and `sru` and `oai` hand them out at those
doors. `ck_record_sets_doors_nested` refuses either door on while `published` is off, so no
machine door hands out a record the library's own catalogue hides. The set stands where an
owner would on each of its Books, as a harvest run does. `DELETE /api/record-sets/{id}` deletes a
set only once none of its Books is left, on the shelf or in the trash:
`DELETE /api/books/record-sets/{id}` withdraws every one to the trash,
`DELETE /api/books/record-sets/{id}/trash` purges the withdrawn, and `fk_books_record_set_id`
restricts the delete besides. Both step as a load does, answering `truncated` until the set is
walked.

**`record_set_loads`.** One row per file read into a set: its `kind` (`full`, `delta` or
`deletes`), its `serialisation` (`iso2709` or `marcxml`), the `charset` an ISO 2709 file is
converted from, its `source` (`upload` or `folder`), `file_name` and `file_sha256`, who ran it,
`started_at`, `finished_at` (null on a load cut short) and its counts. `position` is how many
records it has applied: a load runs in steps, and the next step carries on from there once
the file's digest matches. Deleted with its set. The archive holds both tables.

**`settings`.** A small key/value store for things an admin changes at runtime rather than
at deploy time: the Google Books toggle and API key, the Goodreads lookup toggle, the
default language, the days between reminders, and one group per reminder channel: the
webhook (its toggle, URL and signing secret), mail (its toggle, the seven standard `MAIL_*`
settings and the recipient list) and Telegram (its toggle, bot token and chat id). Values
are strings; `backend/settings_store.py` handles typing. This exists so turning a feature
on does not require an environment change and a restart.

**A settings row is not always the value in force.** Ten of these may be pinned by the
deployment through an environment variable, and where one is, it wins and the app refuses
to store a different value beside it. `settings_store.in_force` is the reader that applies
that rule, and every consumer goes through it rather than through `get_raw`.

**`mail_text_overrides`.** The library's own wording of a sentence the server sends, one row
per `(locale, key)`, the key being one of `backend/mail_text.py`. Beside the `text`, the
`shipped` text when it was saved, so the admin screen can say a release changed the sentence
underneath, and `updated_at` and `updated_by_user_id`. A row for a language not in force is
kept and not sent. Every row is checked against today's rule each time a message is written,
so a row missing a placeholder the release requires sends the shipped text instead. Admin
only, and it rides the backup archive.

**`custom_fields` and `custom_field_values`.** A fact this library keeps about a book that
the schema does not know about. The definition is library wide (a `name`, unique
case-insensitively, and a `kind` of `text` or `url`); the value is per book, one row per
`(book_id, field_id)`, and **exists only when there is something in it**. The first concrete
use, and the reason the pair exists, is a link to the same book in a calibre-web instance.

Two tables rather than a JSON column on `books`, because a rename has to keep every value
under it: a value references the definition by id and never carries its name, so renaming is
one UPDATE of one row. A JSON blob would be a rewrite of every row that mentions the old
name.

`MAX_CUSTOM_FIELDS` is 25 and is **the only ceiling the feature needs**: a book holds at most
one value per definition, so bounding the definitions bounds every book's payload and every
rename's blast radius. `ck_custom_field_values_bounds` refuses a zero-length value, which is
what makes "a book with no value shows nothing" a property of the schema rather than a filter
somebody has to remember, and it caps the value at 500 characters and at 2,000 bytes, neither
of which SQLite's VARCHAR width does. The byte half is what makes the character half bind on
the restore path at all, for the reason `digital_references` gives above.

Whether a value renders as a **link** is decided on every read, not stored:
`custom_fields.link_target` hands back a target only for `http` or `https` with a real host,
no credentials and a parseable port. A `url` field whose value does not survive that is
served as text. See [security.md](security.md).

`custom_fields.created_by_user_id` is the member who defined the row, and it is **read**,
which separates it from the three `created_by_user_id` columns described as provenance
elsewhere on this page. **No module but `backend/fields.py` reads it, except the archive**,
and that includes no schema: a Pydantic field named for a column is populated by reading the
attribute off the row, so declaring one would publish the column to every client with no
attribute access written anywhere. The API answers a derived `renamable` instead.

**The archive is the exception and it is deliberate.** `backend/backup.py` selects every
column of every table it archives and serialises the rows as they come, so it carries this
value and the three provenance ones alike while naming none of them, which is why it is past
both instruments. It is admin only for that reason, which [security.md](security.md) records.
It answers two questions nothing else could: a definer is told
their own field exists even when its only value sits on a book they cannot see, and a
definer may rename it where another member may not. It is nullable and null is not an
error: every row defined before the column has one, so does every row from an archive
taken before it, and null means "no author to ask", which keeps the rule those rows
already had. The rename is open to an admin for any field **they can address**, which is a
weaker version of the asymmetry the delete carries rather than the same one: the delete is
ungated, so a field whose every value sits on somebody's private book is deletable by an
admin and a 404 to rename. `routers/books.rename_custom_field` carries the pair.

**`catalogue_targets`.** One catalogue source as a row: its address, transport, which
indexes it answers on, and the bounds a search is held to. Two kinds of row, told apart by
`is_seeded` and the key, and `ck_catalogue_targets_kind` couples the two: a **seeded** row
is keyed by a `CatalogueSource` value and carries no label, no date and no switch of its
own; a **typed** row, a catalogue an admin added, is keyed by `added_` and eight lower hex
digits and carries all three. `ck_catalogue_targets_typed` holds what a typed row may be:
an ISBN lookup over SRU or Z39.50, with no secret, no meter and no search. Neither rule
closes the set of seeded keys: `sources.Plan.parse` does, by validating a stored settings
row against the enum.

**A seeded row's address is read by nothing on any lookup path, and that is a security
property rather than an oversight.** `main.seed_catalogue_targets` reconciles the seeded rows
against `targets.SEEDED` on every start, so a corrected constant reaches the table instead of
drifting from it, and the lookup path asks the module constant, never the row. `fetch.py` and
`z3950.py` argue they need no host allowlist **because** such an address is a constant. A typed
row's address is the exception, and it is why the row's door is derived from the key's type
(`targets.Target.door`) rather than from a column: every SRU and Z39.50 request asks
`fetch.admit` for its door, and the typed door refuses there until it is built. No writer
clears `is_seeded`, so a library's edit of a seeded source is never a row here.

**`catalogue_target_forks`.** A library's own edit of one seeded source, keyed by the
`CatalogueSource` value, so one per source. An overlay rather than a copy: it holds only
the edited `timeout_seconds` and when it was made, and has no address column, so a seed
correction in a later release still reaches a forked source and no fork can carry an
address. `forks.py` is its one writer, in library mode only; outside it `forks.with_forks`
reads no row, so a fork waits in the table and the source is asked as shipped. A row keyed by a
source this build does not know, or whose bound this build's `targets.Target` refuses, is
skipped on read.

**`catalogue_roster_events`.** The append only history of every change to the library's
catalogue configuration: forks, the list reset, the seeded plan's order and switches,
registry picks and drops, typed catalogues and restores. `roster_log.record` is the one
writer, in the transaction of the change it describes. The actor is kept by id with no
foreign key and by name, so a deleted account keeps its history; each side's snapshot is
JSON bounded at 8 KiB. No route updates or deletes a row, with one exception: `backup.restore`
replaces the whole table with the archive's rows, as it does every table it carries, so the
history is only as trustworthy as the archive. A restore is to append a `RESTORED` event as
the record of that; until its writer exists, nothing marks one.

**`catalogue_credentials`.** A login at one catalogue's server, sealed. Two columns: the
`source` it is for, and an `envelope`.

**Not a settings row, and the difference is whose secret it is.** Every secret `settings`
holds is this deployment's own, sealed in its row under its setting's name. A row here is an institution's account with a third party, held on their behalf,
so the failure mode is leaking somebody else's login. **The username is sealed with the
password rather than stored beside it**, which is why the table is two columns: half a
login is still half a login, this table rides in every archive, and nothing readable is
left in one. An admin reading the database sees a source name and a base64 envelope; an
admin reading an archive sees the same. What opens an envelope is a key the archive does
not carry, and `credentials.seal` binds it to the address it was entered for, so a
credential moved beside another address does not open at all.

`source` is deliberately **not** keyed to the `CatalogueSource` enum and carries no foreign
key into `catalogue_targets`: `backup.restore` deletes and reinserts whole tables through
Core, so a constraint would let one credential for a source a later release dropped fail an
entire restore. Two check constraints refuse what the application could never have written,
which is what makes an archive's word on this column safe to put in a URL. See
[decisions.md](decisions.md) and `backend/credentials.py`.

**`member_logins`.** A member's own login at a service elsewhere, sealed: today a Readwise
access token. The third kind of secret beside the deployment's own and the library's
catalogue logins: owned by one member, replaced or removed only by them, never served back,
and deleted with them, which the foreign key's `ON DELETE CASCADE` carries. The envelope is
sealed with the catalogue key under associated data naming this kind, the service and the
member, so it does not open on another member's row. Beside it, the Readwise pull's state:
`synced_through`, the cursor the next pull asks from, and `last_run_at` and `last_outcome`.
`models.MemberLogin` says why it is not a column on `catalogue_credentials`.

**`opds_servers`.** One OPDS catalogue a household runs, as a row: a `name` for a screen, a
`base_url` a sync walks, and a `credential_key` naming this server's row in
`catalogue_credentials`.

**Its own table rather than a row in `catalogue_targets`, because of that table's key
space.** A household's own server inside the closed enum would be a member's private
holdings selectable as a source answering another member's scan, which is the merge
`enums.SourceFamily` exists to refuse. `credential_key` is **random rather than derived
from the row id**, and that is a defect this table would otherwise have shipped with:
SQLite reuses `max(rowid) + 1` after a delete unless the column is declared
`AUTOINCREMENT`, and this one is not, so a key of `opds-<id>` would hand a newly added
server the sealed login of a deleted one that had that id. Randomness rather than
`AUTOINCREMENT` because sixteen hex characters cannot be reused at all, where the keyword
only stops the counter going backwards. The `opds-` prefix is
what keeps the two key spaces in `catalogue_credentials.source` apart, and it is enforced
by `ck_opds_servers_credential_key` rather than only by the function that generates it,
because `backup.restore` is a second writer and an archive is a file somebody was handed.

## What `user_books` carries beyond a status

`rating` is 1 to 5 or absent, per person for the same reason the status is: a shared shelf
does not mean a shared opinion of what is on it. Goodreads exports carry this, and the
importer parsed it and threw it away for months because there was nowhere to put it.

`started_at` and `finished_at` are **derived from status transitions**, not typed in.
Nobody fills in a date field; everybody moves a book to "reading" when they start it. The
rules, each of which exists for a case that came up:

| Transition | Effect |
|---|---|
| to `reading`, `read` or `did_not_finish` | stamps `started_at` if it is not already set |
| to `read` | stamps `finished_at` if it is not already set |
| to anything but `read` | clears `finished_at` |
| to `unread` or `want_to_read` | clears `started_at` too |

Only stamping what is unset matters more than it looks: a UI with pressable buttons makes
re-selecting the current status easy, and that must not move a date already recording
something true. Clearing on the way back matters for the opposite reason: a book marked
unread again would otherwise sit in "books finished this year" forever.

`did_not_finish` needed **no fourth rule**, and that is the point of listing it in the table
rather than as an exception. It is a claim that reading started, so it stamps `started_at`
alongside the other two; it is not a finish, so the third row already clears `finished_at`
for it. What it must never do is reach the fourth row: clearing `started_at` would erase
that the book was ever picked up, which is the one thing the status is for.

It also deletes no `reading_progress` row. How far somebody got before giving up is exactly
the interesting part.

No migration was needed: `user_books.status` is a plain `String(20)`, so a new member of the
enum is a new value in a text column, and existing rows are untouched.

`wants_to_discuss` is "ask me about this book", and it is **the one column on this table
meant to be read by other people.** The status, the rating and both dates are private to
the member who set them and reach the API only as the caller's own `my_*` fields. This one
is the opposite: a flag whose entire purpose is that somebody browsing the shelf notices it
and asks, so `BookOut.discuss_with` names everybody who has set it, on every book the
caller can see. It discloses the usernames and nothing else, in particular not whether
those members have read the book.

It is NOT NULL with a default of false rather than nullable, unlike `books.lending`. There
is nothing between yes and no here, and absence of the row already means "has not said" for
every member who never touched the book, so a nullable column would be a second and weaker
spelling of the same thing.

Per member rather than per book because two people can hold the same copy and feel entirely
differently about it, which is the same reason the rating is per member.

### Where these rules live

`backend/reading.py` owns the table. A caller asks `Reading.by(db, member_id)` and gets one
member's record, so the `user_id` filter is a property of construction rather than of
remembering, exactly as `Shelf.seen_by` is for the privacy predicate. Absence-means-unread
is `Records.status_of`, the date rules are `_stamp_reading_dates`, and the three writes that
are reading events (`mark`, `mark_each`, `begin`) stamp while the two that are not (`rate`,
`offer_to_discuss`) deliberately do not.

Two module functions read across members and both are named rather than left to a comment:
`discussers()`, for the one public column above, and `resolve_merge()`, which folds
everybody's records onto the surviving book when two rows turn out to be one. Left out, the
losers' rows are cascade deleted and those members lose their history.

`backend/tests/test_reading.py::TestReadingIsTheOnlyWayIn` holds it: no module but
`reading.py`, `shelf.py`, `backup.py` and `models.py` may even import `UserBook`, and the
two ways past a member are counted by call site so neither list grows quietly. `shelf.py`
is on that list because three of its Book listing filters join `user_books`, which is the
Shelf's rule and not this one.

## Progress is a log

`reading_progress` answers "where am I" the same way a bank statement answers "how much
have I got": by recording every movement rather than by keeping one number.

| Column | Rule |
|---|---|
| `user_id`, `book_id` | Whose reading of which book. Personal, like a status |
| `recorded_at` | Server-stamped. Ordered under `(user_id, book_id)`, never on its own |
| `page` | The page reached |
| `percent` | 0 to 100, for anything with no page count |
| `minutes` | How long the sitting was. Optional, and nothing derives from it |

**A log, not a `current_page` column on `user_books`.** A column answers "where am I" and
destroys everything else on every save. The questions this table exists for, "how much did
I read in March" and "how long did that one take", are about the history.

**Exactly one unit per row**, enforced by `ck_reading_progress_one_unit`:
`(page IS NULL) <> (percent IS NULL)`. An audiobook has no pages, and neither has a book
whose `page_count` no provider supplied. Carrying both units on one row would need a rule
for which wins; carrying one needs no such rule. A second CHECK,
`ck_reading_progress_bounds`, refuses page 0, a percent outside 0 to 100, and zero minutes.
Both are in the database and not only in `ProgressCreate`, for the same reason
`ck_loans_one_borrower` is: a restore inserts through Core.

**The displayed percentage is derived, never stored twice.** `page / books.page_count`
when the page count is known, else the stored `percent`, else nothing. Clamped at 100,
because a provider's page count is off by one often enough that the last page computes to
101. `serialisation.derived_percent` is the single definition.

**Recording progress promotes an unstarted book to `reading`** and stamps `started_at`,
through `Reading.begin`, over `_stamp_reading_dates`, which owns those rules. It **never** sets `read`, whatever
the page number: `page_count` is a provider's figure, and there is already an explicit
control for finishing.

**A status change never deletes progress rows.** That is deliberately unlike `started_at`
and `finished_at`, which are derived from the current status and are therefore cleared on
the way back to unread. These rows claim nothing about now, and a re-read is a real thing
whose earlier passes are worth keeping. A merge repoints them onto the surviving book
rather than letting the cascade take them.

## Series and location

`series_name` and `series_index` are two columns on `books`, not a `series` table. A series
has no attributes here beyond a name, and the questions asked of it ("what else is in this
one", "which numbers are missing") are answered by grouping on that name. A table would add
a join and an orphan-cleanup problem to buy nothing.

`series_index` is a **float**: omnibus editions and novellas really are numbered 2.5. The
gap calculation only considers whole numbers, so a 2.5 does not make 2 or 3 look absent.

`location` is free text, indexed. Deliberately not an enum or a table: nobody knows their
own shelf taxonomy before they start, and a wrong vocabulary imposed up front is worse than
a slightly untidy one that grows. `GET /api/books/locations` returns what is in use, which
the UI offers as suggestions rather than as a closed list.

`collection_id` is the other half of "where does this live", and it is the opposite shape: a
real row, because a typo would otherwise make a second shelf rather than a second spelling.
See *Collections* below.

`author` is the third member of the same family and is derived the same way, with one
addition: a table of the decisions grouping cannot make. See *Authors* below.

## Authors

**There is no `authors` table.** `books.author` is a single free text column holding a
**comma separated** credit line, and an author is a name inside it. Everything the author
pages serve is a `GROUP BY` over that column, exactly as the series pages are a `GROUP BY`
over `series_name`. `backend/authorship.py` is the whole of the derivation: it owns the index query, the alias rows and the merge writes, over the pure rules in `backend/authors.py`.

An author is addressed by a **key**, which is derived from the name rather than being an
identity behind it: `authors.author_key(name)` casefolds, strips accents, turns punctuation
into a space and collapses the result. A merge retires the keys it folds along with the
spellings, so a key is exactly as durable as the name, and a link carrying a retired one
resolves through the alias rows rather than by the key surviving. So `J.R.R. Tolkien`, `J. R. R. Tolkien` and `j r r tolkien` are one
person with no decision required of anybody, while `JRR Tolkien` is not: that fold needs the
spaces dropped too, which also folds `Ann Aker` into `Anna Ker`, so it is offered as a
suggestion instead. See [decisions.md](decisions.md), *Three keys*.

**Two stored tables, `author_aliases` and `author_identifiers`, answer different questions
about the same key.**

**`author_aliases`** holds decisions rather than data:

| Column | |
|---|---|
| `alias_key` | the key of the spelling being folded away. **Unique**: a spelling means one person |
| `canonical_name` | the name to show, as a member typed or picked it. Need not be a name any book carries |
| `created_by_user_id` | provenance, read by nothing but the archive's whole table select, and named by no schema field, nullable so deleting an account keeps the library's decisions |

Nothing in it is a foreign key, because there is no author row to point at, and that is what
makes it survive: a spelling no book carries any more leaves an alias that matches nothing
and costs one row, and the same alias starts working again by itself the day an import
re-creates that spelling. Merging never writes to `books`, so undoing one is deleting the
row and the credit lines still say what the covers say.

**`author_identifiers`** holds which record in an external authority file a spelling
means:

| Column | |
|---|---|
| `author_key` | the key of the spelling, the same fold `author_aliases.alias_key` uses |
| `scheme` | which file. The closed set is `enums.AuthorityScheme` and it is the only place that states how many there are: `gnd`, `isni`, `lcnaf`, `orcid`, `viaf`, `wikidata`, and one per national library for Brazil, Argentina, Spain, Portugal, Italy and Chile |
| `identifier` | the number, stored bare without MARC's `(DE-588)` wrapper |
| `provenance` | `catalogue` where a record for this book's own ISBN asserted it, `member` where a person confirmed a candidate |
| `created_by_user_id` | set on a `member` row and null on a `catalogue` one, by check constraint. Provenance: read by nothing but the archive's whole table select, and named by no schema field |
| `asserted_by` | which file the number came from, `enums.AuthoritySupplier`, with no default. `catalogue` exactly where provenance is `catalogue`; `unrecorded` on a row stored before the column, never guessed from provenance |
| `checked_by` | a second file that tied the same number to the same person, or null. Never `member` or `unrecorded`, neither being a file, and never the file in `asserted_by`. lobid checks a member's GND number only where its record for that number names the author. Setting it once is the only change a stored row ever takes |

**Per spelling, not per person**, which is the same shape as the aliases and for a sharper
reason: two spellings a member folded into one author may carry different numbers, and that
disagreement is evidence rather than noise. One row per person would have to pick a winner
at write time with nothing left to inspect, so both are stored and the author listing
reports the conflict. `(author_key, scheme)` is unique, so an identifier cannot be retyped;
correcting a wrong one is a delete, and a later import may write it back.

Like the aliases, nothing here is a foreign key to an author, for the same reason: there is
no author row to point at.

**Splitting is on the comma, and that is not the rule `categories` uses.** Categories are
semicolon joined because Google's category names contain commas; author names contain commas
too, and this field is comma separated anyway. `authors.join_authors` joins names with `", "`,
and a source serving them in catalogue order has each one flipped by `flip_catalogue_name`
before the join. The residue is a name that reached the column in catalogue order regardless
("Le Guin, Ursula K."), which splits into two people; repairing that is what merging is for,
and the `fragment` suggestion rule is aimed at it.

**The privacy rule reaches all of it, and it is on the shelf rather than on the mapping.**
The index is built from one query that applies `visible_to`, so a private book cannot put a
name in the list, add to a count, appear in a suggestion or answer the `?author=` filter. An
author whose every book is private therefore appears for nobody else: nothing they can see is
credited to a spelling that resolves to that person. Merging an author nobody can see is
**404**, not 403.

The **mapping** is library wide: every member resolves a spelling to the same person, so
identity does not fork per reader and an old link resolves the same way for everybody. A
collection's name is **not** a fair comparison here, because which collections a member is
told about depends on the books in them. What is filtered beside the shelf is what a member
has evidence for: a folded spelling is listed, and its undo offered, only where it appears on
a book they can see.

## Copies

A library that genuinely owns two paperbacks of one title has two objects, and the whole
of the previous paragraph is per object. So a copy is a **second row**, an item of the same
instance as the first (*Instances and items*).

**The instance is the difference between a copy and a duplicate**, and that distinction is
the feature. Two instances naming the same book are an accident: the add door refuses a
second one by its ISBN, and `/duplicates` offers whatever slipped past it for merge. Two items
of one instance are a deliberate statement by somebody who pressed "add another copy", and
neither the door nor the duplicate finder touches them.

| | Accidental duplicate | Deliberate copy |
|---|---|---|
| How it arises | A re-scan, a CSV import, a hand entry | `POST /api/books/{id}/copies`, one press |
| The instance | one each | one, shared |
| The add door | refuses a second ISBN | does not apply: the copy carries its instance's |
| `/duplicates` | offers it for merge | answers one row per instance and never reports the copies |
| Merging them | the point | allowed, and means "they were never two objects" |

**The add door is the ISBN's rule, and no database index backs it.** `_free_the_isbn` asks
`recognition` over the Books the caller can see, the Shelf and the trash view: 409 naming the
Book that holds the ISBN, 409 bare where two instances tie, and a purge of the caller's own
trashed holders first. **A Book the caller cannot see refuses nothing** (owner, Q222): the add
creates the caller's own Book beside it, a duplicate only they see, and no answer, count or
error says the other exists. One ISBN is one Book among the Books a member can see. The CSV, OPDS and MARC importers
and the harvest refuse the same way, by `recognition` over an index built once at the start
of the run. A plain unique index cannot say the rule, since the instances a split left share
an ISBN (owner, Q209), and a partial one would need a marker on them kept up to date, which
is the retired copy group token by another name. **The cost, accepted (owner, Q212)**: two
adds of one ISBN racing past the door both land, as two instances, and so does any add or
import landing an ISBN while a long import runs, since its index was built before. Before,
the second answered 500, and an import lost its whole file. `/duplicates` offers each such
pair for merge, which is the remedy.

**No distinguished row.** "Is a copy of" is symmetric: two paperbacks are peers and neither
is the original, and the instance they share is neither of them. So a purge needs no rule: a
purged copy leaves the others on the instance, the last one's purge sweeps it, and a trashed
copy stays an item and comes back a copy on restore.

**Loans needed no change.** `uq_loans_one_open_per_book` is one open loan per book row, and
a copy is a book row, so "one is lent out and one is on the shelf" is already expressible. A
copy **count** column could not have said that, which is why this is rows: see
[decisions.md](decisions.md).

**The accession number is per row.** `books.accession` is the code on a copy's label,
unique over every row, trashed ones included. It is minted from the row id
(`backend/accession.py` says why it has the shape it has) when a copy comes to be owned, in
both modes: added owned by any door, or set to owned later. An unconfirmed import or a
wanted book has none. An owned copy older than numbering on adding is numbered by the upgrade
`e830f2c6b9a3`, unless its id is past what a number carries or another row already
carries the number its id mints, which a merge's moved number can be; such a copy stays
unnumbered, and the bulk action and a stocktake's tick leave it so. Once given it never
changes: an edit, trash and a restore keep it, and a merge fills the keeper's from a loser
but never overwrites one. A keeper that takes an owned copy's number this way becomes owned
if it was unconfirmed or wanted, since the merge says the two rows were one object and one
of them was held. Library mode shows it large on the copy's page, to be pencilled inside
the cover before any label exists; a household shows it at normal size among the copy's
details. Member only: no public surface carries it.

**`books.existing_number` is the number a copy carried before this app**, stamped or written in
from a card catalogue era, recorded by a member on the copy (`PATCH /api/books/{id}`) and read
by every scan as a second label: the desk, maintenance, `GET /api/books/scanned` and the
stocktake find the copy by either column (`Shelf.labelled`). Upper cased, unique over every row
like the label, and refused in the shape of a label, a library card or an ISBN, sound check
digit or not, so a scan never reads it two ways and a misread code stays unreadable at the desk
(`accession.existing_number`). A merge keeps the accession number of a copy it dropped on a
keeper without an existing number, or else a dropped copy's existing number, so a pencilled
number still finds the copy. Shown in the copy's details in both
modes, and beside the large number in library mode. Member only, like the accession number.

**`books.call_number` is a copy's own call number**, for the one copy shelved apart from its
title (ticket 870, Koha's `itemcallnumber`). Null on the usual copy, which shows its title's
class numbers. Where set, its labels print it in place of the class number on a sheet of any
scheme, and the call number column shows it. The two call number sorts file the copy as the
column reads (owner, Q354): its collection's prefix first, unprefixed copies leading, then its own
number in place of the title's class number. `books.call_number_key` holds the own number's key,
filed under whichever shelf rule recognises it (`filing.own_number_key`), written beside the
number and recomputed on a restore. A member's search finds a copy by it; the public catalogue's
and the visit page's never do (Q355). In library mode a reader is shown a held copy's prefix and
own number on its title's record, read off the same public copies as its location (Q356). A
merge fills a keeper without one from a dropped copy. The stamp's paragraph below says when it
clears the spine stamp.

**`books.volume` is which volume or part of its title a copy is**, such as `Bd. 3` or `Disc 2`
(ticket 867, Koha's `enumchron`, an Evergreen part). Free text of one line, null for a copy that
is the whole work. The copy panel edits it and the list of a title's copies shows it, so two
volumes on one record are told apart. It orders, files and finds nothing, and no public surface
carries it. A merge fills a keeper without one from a dropped copy.

**`books.alert` and `books.materials` are what the desk shows with a copy at the scan** (ticket
853, owner Q392; Koha's `materials`, an Evergreen copy alert): a free text alert such as `Check
the map is in the pocket`, and the accompanying materials, such as `1 CD, 1 map`. One line each,
null for none. Every desk scan answers them with the copy, the checkout and the return among
them, at a station too, so they are written for whoever stands there, the borrower included. No
public surface carries them, and a merge fills a keeper without one from a dropped copy.

**`spine_label_printed_at` and `item_label_printed_at`** are when a member last confirmed that
label of the copy came out of the printer, null until then. Two, because a spine is reprinted
on reclassification while the item label, which carries the code, stays. Only
`POST /api/labels/printed` sets them, on the member's word and never on a download. The spine
stamp clears when the class number the copy reads changes: a heading of its instance added,
removed or renumbered (except on a copy with its own call number, whose spine prints no
heading), or the copy moved onto another instance, a merge's included. It clears too when the
rest of what the spine prints changes: the copy's own call number, set, changed or cleared by a
member or filled by a merge; or its collection's prefix, changed on the shelf, or met by moving
the copy to a shelf with another prefix (`models.py`). Nothing clears the item stamp, since the accession number never changes. A merge
carries the item stamp with the accession number, and fills a missing spine stamp from the
latest loser (`folding.py`). Member only, like the number.

**`books.last_seen_at` is when a stocktake last saw the copy**, null until one has (ticket 866,
Koha's `datelastseen`, owner Q399). A label scan or a search tick stamps its copy when it is
scanned. A copy an ISBN scan accounted for is stamped at the close, since an ISBN names a title
and which copy it saw is decided only by reconciling the whole walk. A copy seen while recorded
out is stamped only where its own label or a tick named it (Q189); the report flags it, beside a
button that returns the loan the walk saw it out on. A copy starts without one, and a merge keeps
the latest of the merged rows' (`folding.py`). Member only, like the number.

## Instances and items

A Book row is an **item**: one physical or digital object, with its location, condition,
price, accession number, loans and readers. What the object is a copy of is its **instance**,
the bibliographic description every copy shares: title, author, publisher and the rest of what
a catalogue record supplies. Two paperbacks of one title are two items of one instance.

**The split landed in phases, each a migration.** `title`, the ISBN, the
work facts and the provenance pair are on `instances`, and so are the four tables that describe
the edition: `classifications`, `pending_headings`, `book_identifiers` and `online_links`. So is
the cover: its file is named `<instance id>.<ext>`, and every item shows it under its own id.
`copy_group` is retired: a copy is an item of the same instance. The table of features
holds now, because it says what each feature is about rather than where its columns sit; a row marked
not yet built places a planned feature.

**Two records, not FOLIO's three** (owner, 2026-09-05). What FOLIO keeps on a holdings record,
call number, location and condition, lives on the item. A holdings layer earns its place when
one institution has branches holding one title differently, and this is a two person archive.
Do not reopen it per feature: the table says which layer each one is about.

| Feature | Layer |
|---|---|
| The accession number and the existing number | item |
| Spine and item labels: an item label carries the item's accession number, a spine the instance's class number under the sheet's scheme, read through the item (`routers/labels.py`) | item |
| The circulation desk, loans, patron loans, loan rules and the retention of returned loans | item |
| Loan statistics: `circulation_months` is keyed on the item's id and outlives it | item |
| A scanning station: it adds items, and an ISBN it scans is recognised against instances | both |
| A call number the library assigns, not yet built | item, standing in for holdings |
| The class numbers and subject headings a call number is derived from | instance |
| Identifiers, online links | instance |
| MARC export | instance: one record each, each item the requester sees an `852` and `876` holding |
| Reading status, progress, notes, quotes, highlights, file references | item |
| OAI-PMH and SRU records, MARC `001` | item, by its id (below) |

**Privacy stays on the item.** An instance has no `is_private` and no adder: it is visible to
whoever sees one of its items, and `Shelf` joins it by construction, so `visible_to` reads the
same columns it always did. A query over `instances` that does not go through `Shelf` is a
disclosure, and the privacy guard covers that table and its children for that reason. Anyone
who may write one item edits the shared description, and the edit reaches every sibling, one
another member has since made private included. The one refusal is the other direction: an edit
of the shared description from a private item goes through only when every item of the instance
is private and was added by that member; otherwise it is refused, and that member edits only the
item's own fields, or the description from a public item of their own (owner, 2026-11-23).
Without it a private item's adder would publish their text on a public sibling, or show it to
the member holding another private one. The four tables are part of the description: a heading
picked, a pending set confirmed or discarded, an identifier or a link removed from such an item
is refused the same way. A bulk door skips rather than refuses: an import matching such an item
fills its own fields and writes none of its record's headings or links, and the identifier
backfill leaves it out. A new Book or a new copy is never refused.

**An instance never stands empty.** Destroying its last item destroys it in the same flush,
and so does repointing it to another instance. Two session listeners in `models.py` are the
door: one before every flush, which a purge, an empty trash, a merge and a repoint all pass,
and one after a bulk DELETE on `books`. A Core write on a connection passes neither, so the
restore sweeps itself. Whether an instance is still held is asked past every viewer, since
another member's private item holding it must keep it.
Trashing the last item leaves the instance, invisible, so a restore from the trash needs
nothing. A record the library does not hold is an item with `ownership` UNKNOWN, as it always
was.

**Item ids are the public ids.** OAI identifiers, MARC `001`, public URLs and
accession numbers all name items, and `books` keeps its id sequence. At the migration each
instance takes the lowest id of the items it is built from, and the instance sequence starts
above every book id then held. So a later move of a protocol to instances would keep the
identifier of every single copy record that existed at the migration, and of none added after:
a copy added later takes a Book id and no instance id, so the two sequences overlap. That is
harmless: a cover file is keyed by an instance id and its URL by a Book id (owner, Q225), and
neither is read as the other. The MARC export, one record per instance, writes in `001` the
lowest id of the items the requester sees in it, never the instance's id: that could be another
title's item id, or name a copy the requester cannot see. Each item's id is in its `876 $a`.

**Drifted copies collapse to the widest audience's description.** Nothing stopped a member
editing one copy and not its sibling, so a copy group becomes one instance by a fixed rule: a
public row before a private one (owner, 2026-11-22), then within one audience a live row before
a trashed one, since the public cannot see a trashed row (which binds only a public audience),
then the oldest id. A gap is filled only from a row of the same or a wider audience, and within
the winner's audience from a live row before a trashed one; every value that loses is kept as a private note on its own item, for
that item's adder, or for the lowest id admin where the item has none (owner, 2026-11-23). The
note is dropped only on a deployment with no admin. A group whose rows are all private, to several adders, splits instead into
one instance per adder, each collapsed by the same rule, since those rows never share an
audience (owner, 2026-11-23); a null adder counts as its own adder. So each winner is either
public or has the one adder of every row in its group, and a gap is never filled from a row
less visible than the winner. A split group's instances share its ISBN, which no index
refuses: *Copies* says why. A backup taken before the split restores through the
same rule: the restore calls the upgrade's own function over the archive's rows, so the two
cannot drift. Only an archive the rule cannot read, one with books from both sides of the split
or a book whose id, title, copy group or adder a backup could not have written, is refused,
with nothing changed.

**The ISBN moved by the same rule** (revision `e5d608a3183d`). Each instance takes the first
ISBN of its winner's audience, its items ranked public, live, then oldest; an item whose own
ISBN differs keeps it as a private note, for its adder or the lowest id admin. None was
expected to differ, since a copy took the ISBN of the book it copied. A backup taken before
that revision restores through its `move_isbn`, after the split's rule where the archive is
older still, and a book row it cannot read is refused with nothing changed.

**The four child tables moved by the same rule**, applied to a set rather than a value. Per
instance, its items ranked public, live, then oldest, the rows of every item in the winner's
audience are kept on the instance, the first in rank winning a repeat of the unique key: a union
of rows one audience has already seen discloses nothing. A row of an item outside that audience,
a private item of a public instance, does not reach the instance; where its key is not kept, it
becomes a line of one private note on its item, for its adder or the lowest id admin. No ceiling
is applied at the upgrade or the restore: the caps bind writers, and a dropped heading nothing
regenerates is a loss with no note. A backup taken before that revision restores through the
same function. **The ceilings count per instance**, so `database.hold_book_ceilings` locks the
instance's row with the item's on Postgres: two copies each holding only their own row would
both count seven and both add one.

**A merge still says two rows were one object.** It merges the items, and when their instances
differ the loser's other items become items of the keeper's instance, by a declared transfer
set refused at import when short like `folding.TRANSFERS`; the emptied instance is swept. The
folded instance takes its description by the collapse rule (owner, 2026-11-24): public before
private, then live before trashed, then the keeper's, then the oldest. Live before trashed
keeps one rule with the upgrade and decides nothing in a merge today, since both parties are
read from the member's live shelf. The keeper's ranks before the oldest, so a merge of two
public descriptions keeps the one the member chose. A gap fills only from a description of the
winner's audience, and a private item whose description lost keeps its differing values as a
private note, for its adder or the lowest id admin as at the upgrade. A merge of items all
private keeps the upgrade's split, which is a reading of the collapse rule rather than its
words: moving another adder's item would show that adder a description it never chose. So only
the keeper's adder's items follow, a gap fills from the loser only where the keeper's
description reaches nobody else, and another adder's item keeps its own instance. The ISBN
is part of the description, so a private keeper takes a public loser's and keeps its own as
a note, and a private loser's never fills a public keeper. The loser is deleted, and its
ISBN is what a rescan recognises the book by, so it is kept as a private note on the keeper
for the loser's adder, once for each instance that leaves. A merging member sees only their own
private Books, so that adder is always the merger. The four child tables follow the same
audience: a losing instance's rows reach the folded one only from the winner's audience, under
the ceilings, and a row outside it is noted for the private copy that held it.

**`stocktakes`.** One walk of one shelf location or one collection, by the member who started it, and only that member reads it or appends to it, because what it expected is computed under their shelf. Columns: `started_by_user_id` (cascades with the member), `location` (compared by equality with `books.location`), `collection_id` (a walk of a collection: its expected copies and its name are asked of `Shelving` for the starter on every read, so a collection made restricted later loses both at once; a deleted collection sets it null and keeps the frozen report), `at_station` (a joined station started it, so the report reads the shelf without the member's private copies), `started_at`, `closed_at` and `frozen_result`. Open, the report is derived on read from the sightings and the catalogue as it stands. Closing freezes it into `frozen_result` as JSON and deletes the sightings, so "this shelf was checked on this date and these were missing" stays true however the books move afterwards. A check constraint ties the two together: `closed_at` and `frozen_result` are both null or both set, so a closed stocktake never reads as open nor an open one as stale. A second names at most one shelf: `location` or `collection_id`, never both; a row naming neither is a walk of a collection since deleted. Rows outlive every release, so a field added to the frozen report takes a default.

**`stocktake_sightings`.** One scan during an open stocktake. Columns: `stocktake_id` (cascades), `code` as scanned with the wedge's noise dropped from either end, `client_id`, `seen_at` and `by_search`, set where a walker chose the copy from a search rather than scanning it. A tick stores the copy's accession number as its code, numbering an owned copy that carried none first, the one write a stocktake makes to `books`. It holds the code and never a book id, so a merge, a purge or a restore needs no policy here and `folding.py` is untouched: the copies a code names are resolved on read. `client_id` is the device's own name for the scan and is unique within a stocktake, so a batch pushed twice adds nothing the second time. `seen_at` is when the device read it, which orders a batch pushed late among the rest.

## Collections

**`collections`.** A named part of the shelf: physical and ebook, kept and sold, one
person's and another's. `books.collection_id` is nullable and points at one of them.

**One collection per book, not many.** All three splits above are partitions, so the answer
is a column rather than a join table. A list would need a rule in every filter, sort, export
cell and payload field for a book in three at once, and it would be a second tag system with
a worse picker: tags are already the many-to-many axis, and an overlapping label belongs
there.

**One column holds one axis**, and the three splits above are three axes. Two objects on
different shelves are two rows (see *With copies* below). A **single** object that is both
"Ebooks" and "Sold" has no second row to occupy: pick one axis for the collection and put
the other on a tag. That is the case the multi-axis pitch creates and the one copies does
not answer.

**Null means unfiled, and no collection was ever invented for existing books.** The
migration backfills nothing. A default collection would need a name chosen in one language
for libraries that never asked for the feature, and renaming a seeded string later means a
migration. So "in no collection" is an ordinary permanent state, like a null `format` or
`lending`, and the API names it: `GET /api/books?unfiled=true`.

**A privacy boundary only when marked `restricted`.** Any member may create one, rename it,
and file any book they can write to on any collection but a restricted one. Filing changes
nothing else about who can see the book: a book's visibility is decided by `visible_to()`
alone, which reads the collection's mark and nothing else about it (*`restricted` is the one
value that hides*, below).
`Collection.created_by_user_id` is provenance: no query reads it except the archive, which
selects every column of every table it takes and so reads this one while naming it nowhere,
and no schema declares a field named for it. That is what keeps that true rather than merely
intended, and it is why the rule below is written over books rather than over an owner. Both halves are enforced:
a declaration is read off the row by Pydantic with nothing written in the source, so it takes
an instrument of its own.

**A label is not library wide, and the count was never the only thing it could disclose.** A
collection is named to a member when a book they can see is filed in it, when a book they can
see in the trash is, or when no book at all is. The excluded case is the one that would leak: a
shelf holding books none of which that member may see, whose name tells them those books exist.
Both the count and the row set apply the same question; `backend/disclosure.py` is the one place
it is answered, for tags and custom fields as well, and `backend/shelving.py` asks it for the
list, for the rename and for every write that files a book.

An empty collection is named to everybody, because it names no book and so discloses none.
That is also what keeps a shelf a member just made on the page they made it on, and it makes a
`book_count` of 0 mean empty, or holding only books you can see in the trash, rather than "or
holding books you cannot see".

**Deleting a collection unfiles its books and destroys none.** `ON DELETE SET NULL` in the
database rather than a loop in the handler, because a restore and a hand-edited row reach
the table without passing through one, and a row pointing at a destroyed collection is a
dangling foreign key. That makes `PRAGMA foreign_keys=ON` load bearing here.

**`access` is how the library handles every copy filed there**: `open`, as every collection
was, or `reserved`, for reference, display or closed stacks. Only an admin sets it, at
`PUT /api/collections/{id}/access`; filing stays any member's, because reserved hides
nothing and `visible_to()` does not read it. A copy in a reserved collection lends as a copy
marked never lent does: refused once at a member's session with `not_lendable`, then lent
with the acknowledgement. A station's desk refuses it outright with `reserved_at_a_station`,
which no acknowledgement passes. The mark is read off the shelf at the moment of the loan,
never copied onto the copy, so a copy filed there later follows it. `ck_collections_access`
closes the value set, as `ck_books_ownership` does, so a stray value is refused rather than
read as open.

**`restricted` is the one value that hides**: a collection seen by admins only, the
library's own private shelf. `visible_to()` and `in_trash_for()` read it as an arm beside
`is_private`, with an admin test read live off `users`, and the public shelf reads it with
no admin branch, so the public catalogue, availability, the Lectern, SRU, OAI and the digest
channels never count or name a copy on it. The two arms never read each other: an admin's
own private copy on a restricted shelf is still that admin's alone. Only an admin is told
such a collection exists, so only an admin files a copy in or out; a member who creates a
collection under a restricted one's name is answered 409 rather than given the row, which
tells them a shelf they may not see holds that name. Deleting one, or opening it again, shows
every copy on it that is not private to every member, and the confirmation before either says
so. Its copies are never
lent, by anybody (`code: restricted`), and marking a shelf restricted while a copy on it is
out, or filing a lent copy onto one, is refused with a 409, since either would take the
loan out of its borrower's and its lender's sight. The downgrade past the revision that
added it refuses while any collection carries it.

**`approval` hides nothing and gates the loan**: every member sees a copy on it, and an
admin's own session lends it. A member's lend files a `loan_requests` row an admin approves,
putting the copy aside for its borrower to collect, or declines, and a station's desk is
refused with `approval_at_a_station`, since a station is a shared device. Only an admin
files a copy into or out of one, and a member may not make a copy on it private. A copy
already private when its collection was marked approval is lent as any copy, since no
admin sees it (`lending.needs_approval`). The downgrade past the revision that added it
refuses while any collection carries it.

**`reading_room` hides nothing and lends for the day**: every copy on it is lent inside the
building by any door, a station included, marked on the loan as `in_building` and due at
the library's last closing that day in its time zone, else at 23:59 local (a closed day, no
hours stored, a household, or a lend after closing; UTC with no zone chosen), and never
before the lend. A typed due date is refused, and so is a renewal, and so is a digital loan
of its file, which would leave the building. The downgrade past the revision that added it writes
each such collection back as `reserved`, the nearest mark before it.

**The name is unique case insensitively**, through `uq_collections_name_folded`, a unique
index on the stored `name_folded`. "Ebooks" and "ebooks" as two shelves is a typo nothing
downstream can tell apart.

`name_folded` is `name.lower()`, computed in Python by a `@validates` hook on the model and
written on every ORM write of the name. `name` itself stays exactly what somebody typed,
because that is what a picker shows.

**A functional index on `lower(name)` would be ASCII only** (issue #77). SQLite folds the
26 ASCII letters and leaves every other letter alone, so `Ästhetik` and `ästhetik` would be
two shelves while `Fiction` and `fiction` are one. `COLLATE NOCASE` folds the same 26
letters: measured, `'Ästhetik' = 'ästhetik' COLLATE NOCASE` is 0. A Unicode aware `lower()`
in SQLite needs the ICU extension, which this image does not build. So the fold is in
Python, where it is correct, and the copy that a stored column implies is
kept in step by having exactly one place that derives it. `backup.restore` is the one
writer a validator cannot reach, because Core `insert()` never fires one, so `_parse_row`
recomputes the value on the way in.

**A collection may move its copies on by itself**: `moves_after_days` and
`moves_to_collection_id`, both or neither (`ck_collections_moves_together`). The hourly ticker
moves each copy filed there, trashed copies aside, to the named collection once that many of
the library's calendar days have passed since the copy was added (`books.added_at`), 500 a
tick. This is how a New shelf empties itself. Only an admin sets the pair. Neither end is a
restricted collection, since the ticker would then hide or show copies with nobody deciding so:
a rule is refused on one, a collection at either end of a rule may not be marked restricted,
and the ticker skips a rule that has one all the same. The destination is never the collection
itself (`ck_collections_moves_elsewhere`) or one whose own rule leads back, and deleting it
clears both fields of every rule naming it.

**`call_number_prefix`** is a short mark, such as `REF`, prepended to the call number of every
copy filed in the collection (ticket 870, Evergreen's call number prefixes): the top line of a
spine label, the start of an item label's number and of the call number column. Null for none.
Any member sets it, as any member renames.

### With copies

`collection_id` is **per row, so per copy**, exactly like `location`: the paperback and the
epub of one title are two objects and belong on different shelves. An instance therefore spans
collections, and `POST /api/books/{id}/copies` does not inherit the field, unlike
`is_private`, which it does. The difference is the test for any future per-copy field:
privacy is inherited because getting it wrong discloses a book, and a collection is not
because getting it wrong is visible and one press to correct.

`copy_count` still counts every item of the instance across collections. It answers "how
many do we own", not "how many are on this screen".

The add door's ISBN refusal stays **table-wide** rather than gaining a collection scope.
Scoping it would let "add this book to Ebooks too" create a second instance with the same
ISBN, which is the exact state the refusal exists to prevent. Putting one title in two
collections is a copy, made deliberately, with the copy button.

## Three axes, not one

`ownership`, `lending` and `user_books.status` answer different questions, and conflating
any two of them is the mistake the separation exists to prevent:

| | Question | Scope |
|---|---|---|
| `books.ownership` | Is a copy physically here? | The **object**. One value, shared. |
| `books.lending` | Would we lend it? | The **object**. One value, shared. |
| `user_books.status` | Has this person read it? | The **person**. One row each. |

`lending` is a standing intention and not a state. It is not "is this book out": that is
the open `Loan`, and a book can be marked happy to lend while it is at somebody's house, or
marked never lent and out with a sibling anyway. Storing the answer on the loan would mean
it only existed while the book was somewhere else.

`in_use` is why it is three values rather than a boolean. "I need it myself at the moment"
is a real answer and is not a refusal: come back later, which yes-or-no cannot say. `never`
is the opposite, a rule rather than a state, and nothing about the shelf changes it.

Null rather than a default, like `format` and `condition`: an unanswered question is not an
answer, and a guess written into every imported book at once is worse than a blank, because
nobody re-checks a field that looks filled in.

What creating a loan does about it is in [api.md](api.md) and [decisions.md](decisions.md):
refused once, then allowed.

They are genuinely independent. A library borrowing is read and not owned; an unread gift
is owned and not read.

`unknown` exists because a **Goodreads export cannot answer the ownership question at
all.** It records what somebody read, not what is on their shelf. Defaulting those rows to
`owned` would assert something nobody checked; defaulting them to `not_owned` would be an
equally unfounded guess. So they arrive unverified, the app surfaces how many are waiting,
and a person confirms them in bulk.

Books added by scanning default to `owned`: somebody was holding the book when they
scanned the barcode on its back cover.

## Cascades

Deleting a book removes its `user_books`, `loans`, `access_requests`, `loan_requests`, `pickups`, `notes`, `book_tags`,
`digital_references`, `cover_images` and `custom_field_values` rows, and a purge removes the image files once it commits. Deleting an instance, which the sweep does with its last item, removes its `classifications`, `pending_headings`, `book_identifiers`, `online_links` and `holds` rows and, once it commits, its cover file. Deleting a custom field definition removes its values, and
`custom_fields.remove` does that itself rather than trusting the cascade, for the reason
`delete_tag` clears its association rows: SQLite enforces a foreign key only while
`PRAGMA foreign_keys` is on, and a migration's connection does not have it. A member's `member_logins` and `readwise_books` rows cascade from `users`, the rule that a
member's own login goes with them; no path deletes a member today. Books,
tags, collections and users are never cascade-deleted by anything else: deleting a
collection sets `books.collection_id` to null and leaves every book where it was. There is no delete-account
endpoint, test accounts included: removing a member means deciding what happens to the
books they added, the loans they are in and the notes they wrote.

## The privacy rule

`books.is_private` is the first of the two access controls on content, and it means:
*visible to the account that added it, and to nobody else.* The second is `notes.is_private`,
below, which is narrower: it decides who reads one note on a book the caller can already see.

This is enforced by one shared predicate, `visible_to(user_id)` in `models.py`:

```python
and_(
    Book.deleted_at.is_(None),
    or_(Book.is_private.is_(False), Book.added_by_user_id == user_id),
)
```

**Every query that returns or counts books applies it, and none of them says so.**
`backend/shelf.py` owns the predicate: a caller asks `Shelf.seen_by(db, member_id)` and
narrows what comes back, so visibility is a property of how the query was built rather
than something each endpoint has to remember. Retyped at each call site, it would be
forgotten in some new endpoint, which would leak other people's private books with nothing
else in the stack to catch it.

**The trashed check rides along here on purpose.** Deleting a book stamps `deleted_at`
rather than dropping the row, so an accidental delete can be undone. Hiding a trashed book
needs exactly the same universal reach that privacy does, and every book query already
went through this function, which is why soft deletion did not have to be chased through
twenty call sites. A second rule that every query must remember would be the one eventually
forgotten. The trash view opts out with `in_trash_for(user_id)`, a separate function rather
than a flag on this one: a predicate that means "on the shelf" or "in the trash" depending
on an argument is one a caller can get backwards, and getting it backwards shows every
deleted book in the library. It is the set a member may **see** in the trash, not the set
they may destroy: deleting for good, one book or the whole trash, reaches only the books in
it the caller added, and for an admin also those with no recorded adder.

Three details worth keeping:

- `.is_(False)` rather than `not Book.is_private`. The latter evaluates the Column
  object's Python truthiness and collapses to a constant, silently matching every row. It
  looks more idiomatic and is completely wrong.
- Fetching another user's private book returns **404, not 403**. A 403 would confirm that
  a book with that id exists, which is exactly what privacy is meant to withhold.
- The ISBN check in `_create_book` applies it too. Somebody else's private book holding
  the ISBN is no clash: the caller gets their own Book, since a 409 would confirm the
  hidden one exists (owner, Q222). The check also reads the caller's trash view, which is
  why re-adding a book the caller added, once it is in the trash, purges that row rather
  than reporting a conflict about a book they cannot see on the shelf. A trashed public
  book another member added holding the same ISBN stops the purge, the caller's own rows
  included, and answers 409 `in_trash`; another member's trashed private book is not in
  the trash view and refuses nothing.

**A custom field value obeys this rule without carrying a copy of it.** Every reader and
writer in `custom_fields.py` takes `Book` objects rather than book ids, and a `Book` can only
have been fetched, which means it has already been through the Shelf or through
`dependencies.py`. So there is no second predicate to apply and nothing to forget: a caller
that reaches for a value with an id off a URL gets a type error at the call site.
`CustomField` deliberately carries no `values` relationship, so a definition cannot be walked
to every book's value for it.

**A row under a Book is reached through the Book.** The lookup pairs the row's own id with
that Book rather than trusting the path to name the right one, so a row of another Book is
404 through any Book the caller can see. A row with no Member of its own has no second
question: whoever may write the Book may change it. When a row carries its author, a change
by anyone else is 404 if they cannot read the row and 403 if they can, because its existence
is no secret and only its authorship is; where an admin may change it too, its lookup says so.
Two routes answer otherwise, and each states it at its own site: `delete_highlight` answers
404 to everyone but the author, a shared highlight included, and `decide_access` answers 403
to the requester, who wrote the request and does not decide it. `delete_progress` answering
404 to everyone but the author is the rule itself, since a reading log is listed to its
author alone.

Privacy can be changed by the book's owner or by an admin. Admins can also edit or delete
anyone's note or quote **that they can read**. There is no other privilege difference, and admin does
not bypass a visibility predicate: not the book's in listings, and not the note's, which is
why somebody else's private note answers 404 to an admin as well.

### A note carries the second one

`notes.is_private` means *visible to the member who wrote it, and to nobody else*, and
`note_visible_to(user_id)` in `models.py` is the predicate:

```python
or_(Note.is_private.is_(False), Note.user_id == user_id)
```

It is applied on top of the book's rule rather than instead of it: a caller has already been
through `book_for_read` to be asking for a book's notes at all.

Two things make a second per-row rule affordable here, where the entry on quotes priced it as
too expensive to add. **The population is three functions, all in one module**,
`backend/routers/books.py`, against the twenty-odd listings that made the book's rule need
`shelf.py` to be a seam. And the guard over it is structural: any function under `backend/`
that both queries `Note` and returns one must narrow it, which is a shape rather than a list
of call sites. The guard asserts the population by name as well, so the count above is
recomputed by a test rather than copied from here.

A note the caller cannot read is **404 on every route, never 403**, for the reason a book is:
a 403 confirms the row exists.

**The default is false and the migration adding the column changed no stored row's meaning.**
Every note in an existing database was written into a shared library and has been readable by
the other members since it was saved. Reviews an earlier import wrote are not
retro-privatised, because nothing on the row records that a note came from an import; each is
its author's own note and they can delete it.

### A highlight carries the second one too

`highlights.is_shared` is `notes.is_private` the other way round: false, the default and what
every import writes, means visible to its author alone. `highlight_visible_to(user_id)` in
`models.py` is the predicate, applied on top of the book's rule as the note's is, and the same
structural guard covers it: any function under `backend/` that queries `Highlight` and returns
one must narrow it. Named for what it grants, so the default reads as the safe value.

A highlight hangs off the **book row**, like a quote, because its position is a fact about one
file. It is unique on `(user_id, source, source_key)` and not on the book, so a merge moves
every row without a collision and re-importing a sidecar finds the rows it wrote. No path
deletes a member, so its foreign key to `users` carries no rule. A Readwise row is removed
when Readwise reports the highlight deleted; a KOReader sidecar carries no deletions, so an
import never removes one. A member deletes their own by hand, and `deleted_highlights`
keeps it deleted. A row moved to another Book by either source is private again.

### A private book never leaves the deployment

**Never sent, not never shown**, and the difference is which side of the wire has to be
trusted. "Never shown" is a rule every client has to carry, including clients written
against this API by people this project cannot correct. "Never sent" is a property of the
payload, so it holds whatever reads it.

**A private book is absent, not redacted.** A row with its fields stripped still says the
book is there and lets a stranger count how many were withheld.

The rule has one home per question, the same way the query side does:

| Question | Answered by |
|---|---|
| Which rows may a stranger see? | `Shelf.seen_by_the_public`, which has no ownership arm and leaves out an unpublished record set's Books; at SRU and OAI, `Shelf.seen_over(door)`, which also leaves out a set closed at that door |
| How do those rows stay marked as such? | `shelf.Outbound`, minted by the shelf alone |
| Which serialiser may build the payload? | one that takes an `Outbound`, and they are named |

`Shelf.outbound_page` and `Shelf.outbound_first` are the two ways to a value of that type,
and both refuse a shelf built for a member. So `books_to_public_out` cannot be handed one
member's shelf, which it could when it took a `Sequence[Book]`: a member's shelf carries
that member's own private books and satisfied that annotation exactly.

**Those are the two ways, not merely the two intended ones.** `Outbound.__post_init__`
reads its caller's frame and refuses one outside `shelf.py`, so `dataclasses.replace`,
`copy.replace` and `type(rows)(...)` are refused as well. That check exists because the
weaker rule underneath it could not deliver the claim: an *empty* `Outbound` is one
`Shelf.seen_by_the_public(db).outbound_page(0, 0)` away, and those three then mint one
holding any rows at all while naming the type nowhere, which is a hole a rule reading
source cannot see. What is still reachable, named rather than closed, is fabricating an
instance without calling it into being at all (`__new__` with `object.__setattr__`), which
is not construction and which nobody arrives at by accident.

**`marc.stream` takes plain records rather than an `Outbound`, on purpose.** Its caller is a member
exporting their own shelf, which legitimately carries that member's own private books to
the member who added them. Two serialisers with two types is the evidence the boundary is
on the right axis: `Outbound` does not mean "serialised", it means "addressed to somebody
this deployment cannot name".

Five things enforce it, each seeing what the others cannot:

- **mypy**, at every call site, because the type is on the signature.
- `Outbound.__post_init__`, at run time, whatever spelling the class is reached by. It is
  the only one of the four that does not depend on somebody having named the type.
- `backend/tests/test_shelf.py::TestOnlyTheShelfSaysWhatMayLeave`, which reports any
  construction **that names the type** outside `shelf.py`. It is not made redundant by the
  check above: it fails in CI on a construction that is merely written, where the run time
  check fails only when the line is reached.
- `backend/tests/test_shelf.py::TestTheSerialisersThatMayBuildAnOutboundPayload`, which
  pins the set of functions that take an `Outbound` and the set of calls that ask a shelf
  for one, by equality and with a reason each. Without it "whichever takes an `Outbound`"
  describes the tree rather than constraining it, and a second serialiser is a signature
  nobody reads.
- `backend/tests/test_nothing_private_leaves.py`, which drives **every route this
  application answers with no member resolved**, derived from the live route table, and
  asserts a marked private book comes back from none of them. It meets the rule above at
  the routes and diverges off them: a payload built for a stranger by something that is
  not a route is caught by neither.

**What none of them covers**: anything leaving by something that is not a route. The digest
mailer sends titles to members, a backup carries every row deliberately and is admin only
for that reason, and a catalogue lookup sends an ISBN to a third party. Each is argued
where it lives rather than here.

## Reading it from the API

`BookOut` is two types. `BookColumns` is what a Book row answers for itself; `ViewerFields`
is the twelve that depend on who is asking, and **none of them carries a default**, so a
field computed for eleven and forgotten for the twelfth is a failure at the one construction
site rather than a well formed 200 carrying a plausible wrong answer. `serialisation.books_to_out`
builds both halves and `BookOut.seen_by` assembles them. The wire shape is flat and unchanged.

The twelve:

- `active_loan`: the open `Loan`, or null.
- `my_status`, `my_rating`, `my_started_at`, `my_finished_at`, `my_wants_to_discuss`: the
  caller's row from `user_books`. Absence of a row means unread, which `Reading.status_of` is
  the one place to say. Read through `Reading.of`, one statement for the page.
- `discuss_with`: every member who has offered to talk about this book, the caller
  included. **Not scoped to the caller**, unlike everything else in this list, which is the
  point of the flag rather than an oversight. See *What `user_books` carries* above.
- `my_progress_page`, `my_progress_percent`, `my_progress_recorded_at`: the caller's newest
  row from `reading_progress`. The percentage is the derived one.
- `collection_name`: the name of the collection `collection_id` points at, or null. A
  projection of that row rather than a second copy of it, batched in one statement for the
  page, so a rename is visible on the next fetch and nothing is migrated.
- `copy_count`: how many copies of this title the caller may see, this row included. 1 for
  almost every book, and it counts only visible rows for the same reason everything else
  here does.

All of them are filled in one query each for the whole page, not one per book.
`serialisation.books_to_out` carries the measured statement counts; they are not repeated
here, because a number restated in three places is a number that is wrong in two of them.

Eleven of the twelve depend on *who is asking*, so the same book row serialises differently
for different accounts. Do not cache `BookOut` across users. `collection_name` is the
exception and is on that side anyway, because it has the same failure mode rather than the
same audience: it is computed by the same loop from the same page of queries.

**A payload with no viewer gets `BookColumns`.** `LoanOut.book` is one: a loan is not a
reading record, and while that field was a `BookOut` it was built straight off the ORM
relationship, so two of the three loan routes served `my_status: "unread"` and an empty
`discuss_with` whoever asked. The public catalogue's `PublicBookOut` is the same idea from
the other end, and its reasoning is in [security.md](security.md).

## Connection settings

Three `PRAGMA`s are applied to every SQLite connection in `database.py`. Every one of them
is off, or too short, by default.

| Pragma | Why |
|---|---|
| `foreign_keys=ON` | Off by default, which makes every `ForeignKey` and the `ON DELETE CASCADE` on `book_tags` decorative. Migration `d4a91f3c72e8` had to delete association rows by hand for exactly this reason |
| `journal_mode=WAL` | Without it any write blocks every read for its duration, and this app has writes that are not short: an import, a restore, emptying the trash |
| `busy_timeout=5000` | Turns the remaining contention into a wait rather than an immediate "database is locked" |

## Indexes

Beyond the primary keys and the unique constraints, two sets are worth knowing about.

**Foreign keys** (migration `a17c5b2e94d0`). Not one foreign key column carried an index,
so the notes of one book, one member's shelf and everything under a tag were each a full
scan. Enforcing foreign keys is what made this urgent rather than merely wasteful: SQLite
checks the child side once per deleted parent row, so emptying the trash was quadratic.
`loans.loaned_by_user_id` is deliberately left alone, since nothing queries by it.

**One open loan per book** (migration `f2b8d6a03c17`). A partial unique index on
`loans(book_id) WHERE returned_at IS NULL`. Partial because a book lent, returned and lent
again is two rows with the same `book_id`, and only the open ones are exclusive. The rule
lived in application code in three places and one of them was wrong: merging two records
left both open loans open, so the merged book was out with two people at once.

**Reading progress** (migration `f7c2a1e50b93`). One composite index, on
`(user_id, book_id, recorded_at)`, which is the only question asked of the table: this
member, this book, in order. `recorded_at` deliberately has **no** index of its own: the
per-month statistic reads it under `user_id` and the history reads it under
`(user_id, book_id)`, so the composite serves both, and a second index on an append-only
table would be a write cost with no read behind it.

**The ISBN lookup, and no ISBN rule** (migration `e5d608a3183d`). `ix_instances_isbn`, a
plain index on `instances(isbn)`, because the scan flow looks an ISBN up on every add. It
replaced `uq_books_isbn_single_copy`, the partial unique index on `books(isbn) WHERE
copy_group IS NULL` that `b1e7c94a2d05` made, and `ix_books_isbn`: the rule is the add
door's, as *Copies* says. A trashed row keeps its claim on the ISBN at the door, which is the
trap `_create_book` frees the holders to resolve.

**One file reference per location per book** (migration `b2e94f7c1a03`).
`uq_digital_references_location`, a unique index on
`digital_references(book_id, root_label, relative_path)`. Where the file is **is** the
identity: without it, re-importing a folder somebody imported last month writes a second row
for every file in it. `digital_references.book_id` deliberately carries **no** index of its
own, for the reason `quotes.book_id` does not: this composite leads with the same column and
serves every lookup a standalone one would, so shipping both is a second B-tree written on
every insert with no read behind it.

**One name per collection, case insensitively** (migrations `c2f95a80d417`, then
`e7b3d02a5c94`). `uq_collections_name_folded`, a unique index on the stored `name_folded`.
It began as a functional index on `lower(name)`, on the argument that a stored column is the
same name written twice; what that bought was a rule that held for ASCII and nothing else,
so the second migration reversed it. That migration also **merges** any pair a live library
already holds, into the lower id, because the new index cannot keep both and an upgrade has
nobody to ask. `books.collection_id` is indexed beside it, because filtering the library by
collection is a browse over the whole catalogue rather than a search.

**One person per spelling** (migration `a9c4e7b21d03`). `author_aliases.alias_key` is
unique, so re-merging a spelling somewhere else replaces the row rather than adding a second
one for a reader to choose between. No index on `canonical_name`: the table is read whole on
every author request (it is one row per merge a library has made) and never searched.

**Lending willingness** (migration `d1a7f36b9c58`). `ix_books_lending`, for the same reason
`ix_books_format` exists: "what could we lend the book club" is a filter over the whole
catalogue, which is a browse action rather than a search.

**The live shelf in instance order** (migration `ad3a0a53bd15`).
`ix_books_deleted_at_instance_id`, on `books(deleted_at, instance_id)`, beside
`ix_books_deleted_at`. SQLite keeps no statistics here and reads the live shelf through the
`deleted_at` index, whose equal keys sit in id order, so a page in id order stops early and
a page in instance order sorted the whole shelf, once per page of the MARCXML export. The
second index serves that order; `models.Book` says what else was measured.

`reading_progress.book_id` is indexed as well, for the reason in *Foreign keys* above
rather than for any query: it is a child of a table whose rows get deleted, and purging a
book from the trash checks it once per deleted row.

**Exactly one borrower** (migration `d5c31b7a09fe`). The CHECK constraint
`ck_loans_one_borrower`, whose text is `models.ONE_BORROWER_SQL`. The revision keeps a
copy of its own, deliberately: a revision records what was applied on a day, and one that
imported the constant would change meaning whenever the constant did. That migration drops the
partial index and recreates it around the table rewrite, because batch mode rebuilds a
SQLite table by reflecting it and a partial index returning as a plain unique one would
forbid ever lending a book twice.
