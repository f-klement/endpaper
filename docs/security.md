# Security

What is enforced, where, and why. Read [data-model.md](data-model.md) first for the
privacy rule this builds on.

## Authorization

Access to a book is decided in **one place**: `backend/dependencies.py`. Endpoints ask for
a book through a dependency rather than fetching one and writing their own checks.

| Dependency | Grants | Used by |
|---|---|---|
| `book_for_read` | The book is public, or the caller added it | reading a book, reading and adding notes and quotes, setting your own status |
| `book_for_write` | As above; public books are a shared shelf any member may curate | deleting, tagging, covers, metadata refresh |
| `book_for_owner` | As above, and the caller added it (or is an admin) | changing privacy |

Because "visible" already means *public or mine*, a private book that survives the read
check necessarily belongs to the caller. That is why the write rule needs no separate
private-book branch.

**The resolvers are where the check lives.** A route that skips them lets every
signed in member delete, retag, re-cover or refresh **any** book, including another
member's private one, and read the notes on it by guessing its id.
`backend/tests/test_dependencies.py` is the regression suite for exactly that.

### Absent and forbidden look the same

A book the caller may not see reports **404, not 403**. A 403 would confirm that a book
with that id exists, which is precisely what privacy is meant to withhold. `403` is
reserved for cases where the thing is known to exist but the *decision* is not the
caller's: changing the privacy of a public book someone else added.

### Where the rule is applied

`visible_to()` is a query predicate, not a row-level policy, so **every query that returns
or counts books has to apply it**. That includes the statistics aggregations and the loans
list, which would otherwise disclose the title of a book the caller cannot see along with
who currently has it.

It is applied in exactly one module. `backend/shelf.py` is the only place that imports the
predicate and the only place that builds a query **naming** `Book`, so a new endpoint gets
the rule by asking for a shelf rather than by remembering a filter. "Naming" is the load
bearing word: `backup.py` reads every row of `books` through a loop variable, which no rule
of this shape can see, and it is covered below rather than by that sentence. One named function reads
past a viewer and it is no general escape: `rereading_filtered_rows()`, which takes ids a
caller already filtered. The add door's ISBN rule needs none, because a Book the caller cannot
see refuses nothing (owner, Q222).

Two modules are deliberately outside it. `notifications.py`: the overdue **digest** runs on
a schedule for the library and has no viewer, so it partitions on privacy (`is_(False)` for
the reminders it sends, `is_(True)` for a count of what privacy held back) rather than
filtering by it. `backup.py`: it reads every row of every table so that a restore cannot
produce a library missing rows, which is why it is admin only.

**The exemption covers the digest and nothing else in that module.** The in app channel
added for #86 has a viewer, so it does not inherit it: `notifications.overdue_for_viewer`
is rooted at `Shelf.seen_by(db, viewer.id)` and every clause it adds is about the loan
rather than the book. The overdue page added for #102 reads the same function rather than
a second query, which is what keeps the audience decided in one place as surfaces are
added to it. That is what lets it be the one channel that carries a member's own
private books, and it is `visible_to()`'s existing rule rather than an exception to it.

`backend/tests/test_shelf.py::TestTheShelfIsTheOnlyWayIn` enforces all of that and names
both rather than letting either pass quietly. `backup.py` needs naming most, because it
builds its query from a loop variable and no rule reading the arguments to `query()` can
see it at all.

A fourth pass covers the tables that hang off a book and carry no user of their own:
`classifications`, `custom_field_values` and `book_tags`. Their privacy is entirely the
book's, and an index over one of them ("every DDC number in the library, with a count")
publishes a name and a count over every member's private books while naming no `Book`
anywhere, so the three passes above cannot see it.

The pass reports **every** statement that reads one of those tables and decides nothing
about whether the query is scoped. `Shelf.select()` anchors the FROM at the filtered books
and has never claimed to supply the join condition, so an index written through it with no
join is a cartesian product: measured against a two-book database, it hands one member the
classification of another member's private book. Recognising a correct join by rule failed
five times, each version shown to leak by the next review, while a list of statements a
person had checked held. So the judgement is a person's, recorded
once in an allowlist with a reason beside each. Some of its entries are correct indexes
reported anyway, which is the cost of not guessing.

Which tables are children of `books` is derived from the foreign keys. Which of those
children have a viewer of their own is pinned by hand, because a foreign key to `users` is
not the answer: three tables in this schema carry a `created_by_user_id` no query consults,
and a fourth, `custom_fields`, carries one that is read on purpose. A new child fails a test
until somebody classifies it, so it cannot default to unguarded. Every read is
counted, including those written through the Shelf, so one more statement is a decision
rather than an edit.

### A reading record is private in a second, separate way

A book being visible says nothing about whose reading of it the caller may see. Two members
reading the same public copy is the ordinary case here, and the status, the rating and both
dates in `user_books` are one person's. That is a different rule from the visibility
predicate, not a consequence of it, so it has its own owner: `backend/reading.py`.

Every query there filters on `user_id`, applied by construction. A `Reading` is built from
a member id (`Reading.by(db, member_id)`) and no method on it takes a different one, so
there is no call site that can forget the filter. Two module functions read across members
and both say why in their own docstring: `discussers()`, because `wants_to_discuss` is the
one column on that table meant to be read by other people, and `resolve_merge()`, because a
book merge has to carry everybody's reading history onto the survivor or the rows are
cascade deleted with the losing book.

`backend/tests/test_reading.py::TestReadingIsTheOnlyWayIn` holds it the same way: only
`reading.py`, `shelf.py`, `backup.py` and `models.py` may import `UserBook`, and the two
ways past a member are counted by call site rather than by module, so a second call in a
module already on the list cannot appear quietly. That import check is a proxy for a query
over the table and its blind spots are listed in the file's docstring, the sharpest being
that a lazy read of the `book.user_books` relationship is invisible to it.

### A custom field value carries no privacy rule of its own, by construction

A value hangs off a book, so who may read it is decided entirely by who may read that book.
There is deliberately no second predicate, and no third table's worth of rule to forget.

What makes that structural rather than remembered is one signature choice: **every reader and
writer in `backend/custom_fields.py` takes `Book` objects, never book ids.** A `Book` can only
have been fetched, `shelf.py` owns every many-book query and `dependencies.py` owns the
single-book one, so a caller holding one has already passed `visible_to()`. A caller holding
an id off a URL has not, and the module gives it nothing it can do with one: mypy refuses
`int` where `Book` is declared, at the call site, before anything runs.

`Values.of(db, books)` therefore cannot be handed somebody else's private book, because
getting one is the thing that is impossible. A `values_of(db, book_ids)` beside it would
compile, run and answer with the values on every id passed.

`CustomField` carries no `values` relationship, so a definition cannot be walked to every
book's value for it, and the endpoint that lists definitions publishes **no usage count**:
a count is drawn across books the caller may not see, so it would have to be scoped to the
viewer, and a viewer-scoped number in a delete confirmation would understate what is about to
be destroyed. The confirmation says "every book" instead. Which definitions that endpoint
lists at all is the next section.

`backend/tests/test_custom_fields.py::TestOnlyABookReachesAValue` holds it in three passes. An
**import** pass, so no module but `custom_fields.py`, `models.py`, `backup.py` and
`disclosure.py` may hold `CustomFieldValue`. A **touch** pass over the module's own AST, reporting
any public function whose body names the table and that takes no `Book`. And a **name** pass,
so a parameter that mentions a book is annotated with `Book`.

The fourth of those is the one that takes no `Book`, and it is a different question rather
than an exemption. `backend/disclosure.py` asks which entries of a vocabulary a member may be
told exist, custom field **definitions** among them, which is the question in the section
below. For custom fields it reads `custom_field_values` three times and every read selects
`field_id` and nothing else, so no value, no book and no count crosses out of it. Two of the
three go through the Shelf in `disclosure.py`. The third is `shelf.entries_any_book_carries`,
unscoped on purpose, and its docstring says why.

The touch pass is written that way because the version it replaced was not enforcement: it
enumerated the two functions that existed by hand, so adding `values_of(db, book_ids)` passed
it, and the module docstring named that exact function as the thing being prevented.

Two names are exempt and they are two different rules rather than one hatch. `remove` deletes
every value under one definition across the whole library, which is what deleting a field
means and cannot be scoped to a viewer, and is admin only for that reason. `resolve_merge`
rewrites rows for books nobody is holding, or a merge silently destroys them. Their call sites
are counted, so a third cannot appear inside a module already on the list.

The blind spots are listed in that file's docstring, the sharpest being that a lazy read of
`book.custom_field_values` is invisible to all three, which is the safe case because the book
it hangs off has already been through the Shelf.

### A custom field's name is a member's words, so who may be told it exists is a question

A value is safe because it hangs off a book. A **definition** hangs off nothing: the row
names at most one member, the one recorded as defining it. So for anybody else nothing in
the row says who may be told about it. The name is free text somebody typed, and without a
rule it would reach every member on every page that draws the field picker.

`backend/disclosure.py` answers it for every vocabulary, and `backend/fields.py` is the custom
field arm, as `backend/shelving.py` is the collection arm.
`Fields.seen_by(db, viewer_id).listable()` admits a definition on four arms: a book the
viewer can see holds a value in it, a book in the viewer's trash does, no book at all does, or
**this member defined it**. That arm is one of the two things
`custom_fields.created_by_user_id` exists for: a definer whose only value lands on somebody
else's private book fails the other three and loses the field from their own settings page.
The other is the refusal below. `Fields.addressable(field_id)` is the same predicate
for an id the caller named, and it answers 404 from the rename and from the value write, which
is the answer an id no row carries already gets.

**The rename can also answer 403**, which is the one refusal here that is not about existence.
`Fields.renamable` is asked only after `addressable` has admitted the id, so the row's
existence is already disclosed and saying whose it is adds nothing: a definer may rename their
own field, an admin may rename any field they can address, and a field with **no** recorded
author is renamable by anybody, which is every field defined before the column existed and
every field in an archive taken before it.

**The value write is the door that makes the list worth scoping**, because its 200 returns the
book's whole list and every entry carries `name`. Ungated, writing a guessed id on a book of
your own reads any field's name straight off the response.

**The admin delete is deliberately not gated.** An admin has no privilege over another member's
private books, so gating it would leave a field whose every value sits on those books
undeletable for good, and with a library-wide ceiling of 25 definitions the delete is the only
verb that frees a slot.

What stays open is stated rather than left to be found.

| open | why it is open |
|---|---|
| defining a name that exists hands back the stored row | uniqueness is whole-table of necessity, so a scoped check would answer "free" for a name already taken. Whether the collision should still return the row is a ruling nobody has made |
| refusal at `MAX_CUSTOM_FIELDS` | a member who lists three and is refused at the cap learns twenty-two exist. The oracle is the refusal event, so no wording closes it: a member who never reads this source defines until it fires and subtracts |
| the ids are consecutive integers | a filtered list reading 1, 2, 5 says rows exist between them |
| each listed row says whether you may rename it | `CustomFieldOut.renamable` is the answer the rename would give, so a control is drawn only where it works. On the **list** the other two causes cannot arise, so for a member who is not an admin a false flag reads exactly "somebody else defined this". That used to take a rename request and its 403; it is now on every page load. No application log records any of it, and the access log this project's own serving command produces records every request, so what the change removes is the one line that was distinctive: a refusal on a path normal use never produces, carrying the field id, becomes the request every settings page load makes |
| for an admin, that flag on a **collision** names a hidden field | the admin arm means the author half never refuses, so retyping a name and getting a false flag tells an admin that a field by that exact name exists and every value in it sits on books they cannot see. One request, no write, and the same change of signal as the row above: a distinctive refusal becomes a request indistinguishable from a legitimate define. **Nothing bounds the guessing**: no rate limiter on the route, no counter anywhere, so a dictionary of candidate names can be walked at one request each, which is what makes this enumeration rather than one bit about a name somebody already had. For everybody else the two causes collide, which is what keeps it quiet for them |

**The first of those is not a way back.** Retyping the name gives
you the definition and nothing else: `define` writes no value and takes no authorship, so the
arms answer exactly as before and the next write is still a 404. A loop, not a recovery, which
is the same pair `backend/shelving.py` records for collections. The way back needs an admin,
whose only verb destroys every value under the row.

**Who is in that loop narrowed when the fourth arm arrived, and the loop did not.** A member
recorded as the field's author is admitted by that arm whatever carries it, so they never
enter it. Everybody else does, and **on the morning of the upgrade that is everybody**: the
migration backfills no author, and the arm matches a recorded id rather than a definer in the
abstract.

The rename's 409 does not name the field it clashed with, which would leak a hidden name to
anybody who guessed it.

### A custom field that holds a link is re-checked on every read

`<a href>` is one of the two places a browser turns a string into code, and a custom field
value is member supplied. Two mechanisms guard it, and the second is the one that matters.

**The kind is declared, never detected.** Only a field the library defined as `url` can
produce a link, so a member typing prose that begins with `http` into a text field gets text.

**The declaration is not the permission.** `custom_fields.link_target` re-reads the stored
value on every serialisation and returns a target only for `http` or `https` with a real host,
no credentials, and a port `urlsplit` can parse. **Seven** things a person can type are
refused, counted against that function:

1. whitespace or a backslash anywhere in the value
2. a value `urlsplit` cannot parse at all, which raises rather than returning
3. any scheme that is not `http` or `https`: `javascript:`, `data:`, `vbscript:`, and a
   scheme relative `//host`, which parses to no scheme at all
4. a username or password, which reads as the first host and navigates to the second
5. port zero, which is a link no browser will follow
6. a percent escape in the **host**
7. no host, or one with an empty label

So a row that reached the table without passing the write check is served as text, and there
is such a path: `backup.restore` inserts through Core, where neither a Pydantic model nor an
ORM validator fires. That is the same trap `Book.cover_url` records, answered at the read end
rather than by asking one more writer to remember.

### A link can name one host and go to another, and that is the sharpest thing here

The library is shared, so a member can store a link another member clicks. Python's `urlsplit`
and a browser's WHATWG parser read a **different host** out of some of the same strings, and
every such string is a phishing link that reads as somewhere this household trusts.

Three separators, measured 2026-08-27 against `new URL(...).host`. WHATWG maps U+3002
IDEOGRAPHIC FULL STOP, U+FF0E FULLWIDTH FULL STOP and U+FF61 HALFWIDTH IDEOGRAPHIC FULL STOP
onto `.` before splitting labels; Python does not. `https://calibre.example。evil.example/x`
is one host label here and a registrable domain of `evil.example` there.

These are **rewritten, not refused**. The value stored becomes
`https://calibre.example.evil.example/x`, so the link resolves where the browser was always
going to send it **and says so**, which is strictly better than a 422 that hides the trick
from the member who typed it.

**Percent escapes in the host are refused instead**, and refusing them is what makes the
mapping above worth anything. WHATWG percent-decodes the host *before* it runs IDNA, so `%2e`
is the same divergence one step earlier and the separator table never sees it. Measured, all
three resolving to `evil.example`:

    calibre.example%2eevil.example        -> calibre.example.evil.example
    calibre.example%2Eevil.example        -> calibre.example.evil.example
    calibre.example%ef%bc%8eevil.example  -> calibre.example.evil.example

It cannot be repaired the way a literal separator can, because decoding is recursive
(`%252e`) and encodes more than separators: `%00` and `%2f` in a host both stored as links a
browser then throws on. The path and the query are untouched, so `/book/12%20a` is a link.

**Whitespace and a backslash are refused for the same reason and cannot be rewritten at all.**
A browser ends the authority at a backslash and Python does not, so
`http://good.example\.evil.example/x` is one host here and `good.example` with a path of
`/.evil.example/x` there. `new URL()` throws outright on whitespace, so an href built from it
is a link nothing can follow. `schemas/custom_field.py` removes control characters before the
seam sees them, which is why a **tab** in a host is stored clean rather than refused; a
literal space survives that tidy and is refused here.

**The rewrite is what creates the sharpest case, and the read end is where it is closed.** The
anchor's text is the stored `value` and its destination is `href`, so serving a rewritten
target beside an unrewritten value names one registrable domain and resolves another: exactly
the deception, produced by the repair. `custom_fields.values_on` therefore serves `href` **only
when it equals `value`**, so a row this app wrote keeps its link and a row it did not write is
served as text. That is free rather than a trade, because `link_target` is idempotent: measured
over twelve accepted inputs, including a case folded scheme and a dropped empty query,
`link_target(link_target(x)) == link_target(x)` every time.

`frontend/src/lib/safeHref.ts` repeats both tests before handing a string to an `<a>`: the
value and the href must be one string, and the authority must carry none of the four
characters. Not belt and braces for its own sake. React 19 renders `href="javascript:..."` with
no warning and no error, so a component that interpolates a server value straight into `href`
is trusting the server for something the framework will not check, and this module exists for
the row the server never wrote.

**Its authority test reads the raw string, and getting that substring right is where two holes
have been**, both a step earlier than the pattern looked. WHATWG strips leading C0-or-space and
removes every tab and newline **before** parsing, so `^` is not the start of the URL; and after
a special scheme it consumes any run of `/` or `\`, so `https:/host`, `https:///host` and
`https:\\host` all have an authority. Measured against `new URL(...).host` rather than reasoned
from the spec, over seventeen refusals and eight acceptances. C0-or-space rather than `trim()`,
which leaves `\u0001`, `\u0007` and `\u001f` where a browser strips them.

It tests those characters rather than comparing `parsed.href` to its input, because the two
parsers normalise legitimately different things and a stored `https://a.example` compares
unequal to the browser's `https://a.example/`, which would break a working link on the first
trailing slash.

**One divergence is named and deliberately not closed.** UTS-46 **deletes** ignored code
points, so a host carrying a soft hyphen, a zero width space or a byte order mark stores as
typed and resolves without them. Deletion can only shorten a host, so it cannot reach a domain
the text does not already name, and the characters are invisible in the link text as well as
absent from the destination. That is the whole difference from `%2e` and U+3002, which
**lengthen** the host and put a different registrable domain behind the same text.

**A third piece of the declaration is guarded in the schema rather than at the read end.**
`custom_fields.kind` is a plain VARCHAR holding an enum, and `CustomFieldOut.kind` is typed,
so one row carrying anything else makes Pydantic raise while serialising the library wide
definitions route: one restored row, and every member's settings page answers 500 for good.
`ck_custom_fields_kind` refuses the insert, which is the only place it can be refused, since
`backup.restore` writes through Core. `custom_fields._kind_of` degrades an unrecognised kind
to text at the per book read end, for a database restored from an archive older than the
constraint, and it degrades in the safe direction: a text field never links whatever it holds.

`covers.is_renderable` is deliberately not reused. It exists to keep an `<img src>` inside
`COVER_HOSTS`, because a cover is fetched by the page; a custom field is a link a reader
chooses to follow, to a system this app has never heard of, so a host allowlist would refuse
the one URL the feature was built for. What is shared is one hard-won line: `urlsplit(...).port`
**raises** on a port past 65535, so a single stored `https://host:99999/x` would be a poisoned
row that 500s every read of that book, for good.

`http` is allowed as well as `https`, unlike a cover: a link is a navigation rather than a
subresource, so no browser blocks it as mixed content, and the calibre-web instance this
exists for is on a LAN with no certificate. **This is an outbound link and not a fetch**: the
server never requests the URL, so it is not an SSRF surface, and nothing about it reaches the
CSP.

### Deleting a custom field is admin only

The same split `delete_tag` makes, and the sharper case of it. Defining a field is additive,
changes no book and is open to any member, exactly as inventing a tag is. Deleting one
destroys, in one request with no undo, content every member typed by hand, on books the caller
cannot necessarily see. The row records who **defined** it, which is who may rename it, and
that is not an owner of the content under it: the values were typed by everybody, so there is
still nobody to ask.

## Authentication

Stateless JWT, HS256, seven-day expiry. There is no refresh token and no server-side
session, so **there is nothing to revoke**: a token stays valid until it expires. Changing
`SECRET_KEY` invalidates every outstanding token at once and is the only revocation
mechanism available.

### The app refuses to boot with a guessable key

`config.validate_secret_key()` runs before anything else in `init_db()`. Outside
`APP_ENV=dev`, a `SECRET_KEY` that is one of the shipped placeholders, or shorter than 32
bytes, is a **startup failure**. Booting with the example key means every session token is
forgeable by anyone who has read the repository, and the alternative to failing loudly is
an app that looks healthy while being trivially impersonable.

### Login does not enforce the registration password policy

`UserCreate` requires 8 characters; `LoginRequest` does not. Two reasons, both real:
accounts created before the policy existed have shorter passwords and would be locked out
of their own library, and a 422 "too short" is a *different* response from a 401 "wrong",
which tells an attacker something about the stored password.

Login also reports the same message for an unknown username as for a wrong password.
Differing responses let an attacker enumerate accounts.

### An empty password is refused everywhere it could mean "anonymous"

An LDAP bind with a DN and an **empty** password is not a failed login. Most directories
accept it as an *unauthenticated bind*, which succeeds and returns nothing useful, so the
caller sees "connected" while every subsequent check silently misbehaves. It is guarded at
three layers, deliberately redundant:

1. `has_password()` treats empty **and whitespace-only** as absent.
2. `_connect()` refuses to bind as a named user without one, with a message naming the
   variable to set.
3. `validate_auth_config()` **fails at startup** if `LDAP_BIND_DN` is set without
   `LDAP_BIND_PASSWORD`, so this is a deployment error rather than a runtime surprise.

The same rule applies to local accounts: a password field that is empty or blank never
reaches the hasher.

### Directory filters are escaped

Usernames are inserted into LDAP filters through `escape_filter_chars`. An unescaped `*` or
`)` in a username is the LDAP equivalent of SQL injection.

### Proxy auth trusts headers, and is safe only behind a proxy that sets them

`AUTH_MODE=proxy` takes the identity from request headers. That is safe **only** if the
proxy sets those headers itself and strips any arriving from the client; otherwise anyone
can name themselves admin. The module says so in a docstring that is deliberately hard to
miss, and the mode is not the default.

### An admin can be signed in as a test account, and as nothing else

`POST /auth/switch` exchanges a password the admin supplies for a token on another
account. It is a login performed on that account's behalf, not impersonation, and two
things keep it that way.

**The target must be an admin-created test account** (`users.is_test_account`, which
implies a local `auth_source` and a stored hash). `models.is_switch_target` is that rule,
in one function, and a **directory-backed account is never a target, in any mode**. An
admin able to mint a session for an LDAP or proxy member could read that member's private
books, and per-book privacy is the single promise the data model makes. A local account
from before a deployment moved to a directory is excluded by the same rule: it belongs to
a real person, and under `ldap` or `proxy` its old password is not an authentication path
any more.

**The password is required and checked** with the ordinary `verify_password`. The admin
knows it because the admin set it. Removing that check is what would turn this into
impersonation.

Everything else follows from those two. A name that is not a test account is a 404 and a
wrong password is a 401, which does not help anyone enumerate accounts, because the caller
is an admin who can already list them all. The switch is logged at WARNING with both
accounts' ids. The token is an ordinary session token with the scoped cover cookie beside it,
so nothing downstream has to know how the session began.

Getting back: under `local` and `ldap` the admin's own token was replaced, so they sign in
again, and the UI says so before the switch rather than after. Under `proxy` nothing was
replaced, so discarding the token is enough.

### Under proxy auth, a token overrides the header only for a switch

`AUTH_MODE=proxy` cannot ignore tokens: a switched session has to win over the header until
it is dropped.

The acceptance is deliberately narrow. `auth._switch_session` takes a token only when the
account it names is **still** a switch target, so it is not a claim inside the token that
somebody has to remember to set, and it stops mattering the moment the flag comes off the
row. Accepting any valid token would also revive tokens minted before a deployment moved
to proxy auth, and those name real members with real libraries.

A token that is expired, forged or no longer a switch target falls back to the header
rather than failing. The header is the identity the deployment has already authenticated,
so falling back is never a gain in privilege, and failing closed would strand whoever
holds a stale token behind an error page with no control on screen to clear it.

The cover route applies the same rule to the cover cookie, and only there: an `<img>` sends
no Authorization header, so without it a switched session shows the test account's library
with a hole where every cover only it can see should be. `POST /auth/logout` deletes that
cookie, which is what the "return to my account" control calls.

**A switched session survives the tab being closed.** The token lasts seven days and the
cookie a day, both in the browser, so under proxy the next person at that machine is served
the test account rather than themselves until somebody uses "Return to my account": books
they add are attributed to the test account, and they see its private books. Ending a
switch is a deliberate act, and on a shared machine it is the one that matters.

**And there is no way to end one from the server.** Nothing clears `is_test_account`, so
"the acceptance narrows the moment the flag comes off the row" describes a hand-edited row,
not an operator control. The only revocations that exist are that edit and a `SECRET_KEY`
rotation, which ends every session in the deployment.

### A directory identity never adopts a test account

`upsert_directory_user` matches on **username**. A directory identity named like a test
account would otherwise inherit its row, its books, its loans and its notes, and the test
account would silently stop being a valid switch target. It is renamed aside instead, at
WARNING and naming both names. See [decisions.md](decisions.md) for why renaming rather
than refusing the sign-in.

### A member's address is served only where it is named

`users.email` is deliberately not a field on `UserOut`, which is served inside every book
payload and by the member list: a field there would disclose an address to every member who
can see a book. It is served by `GET /api/users/me/email` (the caller's own, no member id
in the route so there is nothing to authorize) and by the two admin routes, and nowhere
else, four routes in all. `tests/test_house_rules.py::TestAnAddressIsServedOnlyWhereItIsNamed`
walks every Pydantic model this app builds and fails if **any** other one puts an address in
front of a caller, because the rule is worth more than an intention.

It asks pydantic for each model's **wire** names rather than reading Python field names,
and takes a fixed point over field annotations. Without either, two evasions pass: `mailbox:
str = Field(serialization_alias="email")` on `UserOut`, which `from_attributes` fills from
`User.email` and FastAPI serialises `by_alias=True`, so every book payload would have carried
it; and a model with a `MemberEmailOut` field, which carries the whole address model and has
no address field of its own. Both are caught, along with four more spellings of the same two
families.

A value arriving from a directory or an upstream header is checked with
`mailer.looks_like_address` before it is stored, which is the same rule the household
recipient list passes. It refuses whitespace anywhere, a **trailing** newline included,
every control and non printing character, and the comma and semicolon that turn one `To`
header into two. The trailing newline is named because it is the spelling a pattern anchored
with `$` under `match` accepts, since `$` matches before a final newline. Four independent
`.strip()` calls in the callers would hide that, and a control that holds only because of its
callers is not a control. It is `fullmatch` plus a Unicode category test, and
`tests/test_mailer.py` pins the newline and the NUL.

It is bounded at `mailer.MAX_ADDRESS` first, because SQLite does not enforce a column
width: the 2026-08-18 incident was a 4000 character `Remote-User` writing a 4000 character
account.

Where a directory owns the address the app refuses a write with **409** rather than
accepting one the next sign in would revert. The log line records that an address was set
or cleared and never the address itself, for the reason `mailer._deliver` logs a count of
refused recipients rather than a list.

### In library mode every member staffs the desk, and reads a patron as the desk needs

**Any member signed in, in library mode, registers a patron, finds one, lends to one and
takes a fee** (Q231, as Q94 opened checkout). There is no desk role: every member is staff
there. A household gains nothing, since each door is a 404 or a 403 outside library mode.
What a member can read of a patron's personal data is held to what the desk needs:

| Door | What a member reads |
|---|---|
| `POST /api/patron-search` | the names, the card's last four and the expiry; matched by name or by the whole card or its last four, never by email |
| `POST /api/patron-registrations` | the name, the whole card number and the expiry of the patron just registered, so the card can be handed over; none of the contact details typed |
| `POST /api/loans/desk/card` | the patron's id and whether fees are due, which opens the payment panel; no name and no amount |
| `POST /api/loans` naming `loaned_to_patron_id` | `to_patron`, a flag: the loan names nobody to a member (`patrons.named_on_loans`). A patron at the fee limit is refused outright, and the desk's checkout is where a member lends anyway |
| `GET /api/patrons/{patron_id}/fees` | the open total and the fee lines still owed or with money due back, each with its kind, dates, amounts and the title if the member may see the copy; no other closed line, no receipt and no refund (Q132) |
| `POST /api/patrons/{patron_id}/payments` | the receipt of the payment just taken |
| `POST /api/patrons/{patron_id}/card-fee` | the yearly card fee just charged, at the amount the patron's rule sets and never one the member types (Q267) |
| `GET /api/patron-records/{patron_id}`, `POST .../notes`, `POST .../renewal` | the names, the card's last four, the expiry and whether it renews free, the category and the no fees mark, whether an account exists, open loans, the loan history retention keeps, the open total and the open fee lines, and the staff notes; adding a note (Q132, Q133); renewing a registration no card fee is charged for, a year at the rule's reckoning (ticket 877). No contact detail |

Neither fee door names the patron, or carries the card number, a hand charge's reason or a
void's reason, exactly as a station reads them (`routers/fees.py`'s `_at_a_counter`). A fee
door and the record answer any patron id, so a member walking ids learns which exist, whose
they are and what each owes; that is the desk's own question, asked of the person at the
counter (Q132, Q231). **What stays an admin's**: the full search over email and card prefix,
contact details, editing, erasing, cards, accounts and invitations, a patron's closed fees
and receipts, the refunds given, waiving, charging by hand, voiding a receipt or a refund,
reading a receipt by id or the fee log, typing a replacement amount at a declare lost (Q254),
and every category and fee setting. A member's registration carries no fee terms, since a
category or an exemption decides what somebody is charged. A station enrolled for a member
reads the bill, takes a payment and charges the yearly card fee as that member could, and gives a
refund, which a member's own session may not (Q187, Q233); it registers nobody, since the
registration carries no `station_route` mark.

### A KOReader device signs in with a password minted for it, at one unauthenticated path

KOReader cannot complete a sign in page, so `/kosync/` answers without a session and a
device sends the member's username and `md5(password)` on every call. **The password is a
sync password this library mints, never the member's login**: sixteen characters drawn at
random from 31, about 79 bits, shown once and stored only as SHA-256 of what the device
sends. A fast hash is enough because nothing about it was chosen by a person, so there is
no dictionary to walk, and a push arrives every few minutes against a 5 second budget.
Minting another or revoking it refuses every device using the old one from its next call.
**A password reset and the operator's recovery revoke it too**, through the one function
that sets an account's session cutoff (`accounts.end_every_session`), so whoever held a
session before the recovery cannot keep a device signed in after it. A restore is the other
writer of that cutoff: it brings back every `users` column as archived, the sync digest
with the password hash, and ends every session in the library by the token epoch. An admin
can sign any member out of every session and device at once, which is how a person removed
from a directory is shut out: under directory auth a token already issued stays good for its
week without asking the directory, so revoking the sync password alone would let it mint
another.

**Who exists is not disclosed.** An unknown username, a wrong key and a member with no sync
password are the same 401 with the same body, and each compares a digest. Each refusal is
logged once at warning with the client's address and never the name or the key,
so a run of guesses reaches the log; nothing limits them, because sixteen random
characters are not guessed. The MD5 the
protocol sends is the only confidentiality the scheme has besides TLS, which is why the
password is a throwaway rather than anything reused.

**Behind a sign in proxy, the exemption is the `/kosync/` prefix and nothing wider.** Every
other path under proxy auth trusts the identity header the proxy sets; nothing under
`/kosync/` reads one, so the exemption grants a caller the protocol and nothing else.
Everything a device reports is its member's own: a document row is keyed by member, and a
Book is reached only through the shelf for that member.

### A reader app signs in to the OPDS feed with the same sync password, on every request

A reading app that borrows files (`/opds`, `backend/routers/reader_apps.py`) cannot complete a
sign in page either, so it sends HTTP Basic with the member's username and **their sync
password**, checked by the same comparison `/kosync/` makes. The account's own password and a
session token do not sign in. One secret per member keeps one revocation: minting another, **Sign
out every device**, a reset and the operator's recovery each sign every reading device out of
both doors. Both doors sign in through `accounts.device_member`, so an account the web app
refuses for want of a confirmed address is refused here too.

**The feed needs TLS.** Basic carries the sync password itself, encoded and not hidden, so a
feed request read off a plain http connection opens both doors; a KOReader push read the same
way carries only the MD5, which the feed does not accept.

**What that widens, and why it is accepted.** The sync password used to open progress sync
only; it now also lists the member's file loans, borrows and downloads. Whoever holds it can
borrow as the member, within the member's own limits, and download the member's loans while their
links last. It does not reach the app's API, a session, or another member's row. A separate
reader password was the alternative: a migration and a second secret to revoke for no gain in
what either can open, since both live on the same devices.

**Nothing here sees more than the member's session does.** Every Book is rooted at
`Shelf.seen_by` the member, every loan at `digital_loans.held_by`, and a borrow and a download
run `digital_loans`' own rules and answer the app routes' own refusals. A Book the member cannot
see and another member's download link are both 404. A patron has no `User`, so no patron
credential signs in. Each document is `Cache-Control: private, no-store`, and every link in one
is a path, so no `Host` header a caller sent reaches a document.

**Library mode only, decided before any credential is read**: a household answers 404 at every
path, so the feed confirms nothing about accounts there. A refused sign in is 401 with the
Authentication for OPDS document, the same for an unknown username and a wrong password, logged
once at warning with the client's address and never the credential.

**A borrow answers a GET as well as a POST, because a reader app follows the link with a GET.**
Thorium fetches a borrow link typed as a publication and reads the publication it answers. A GET
that writes is what any page can send with an image, and a browser that has remembered the
member's Basic credentials for the feed sends them along, as Basic has no `SameSite`. So a
borrow a browser marks as sent by another site (`Sec-Fetch-Site` other than `same-origin` or
`none`) is 404, by either method; a reader app sends no such header. What is left is a browser
too old to send it: the harm there is a loan the member could have made themselves, which they
give back early. A licence fetch writes too, issuing the borrower's licence at the first
fetch, and is not refused across sites: the harm is that licence issued early. No file and no
document is read across sites, since the answer is not readable by the page that sent it.
Behind a sign in proxy the exemption is the `/opds` prefix and nothing wider, as for
`/kosync/`, and nothing under it reads a proxy header.

### A scanning station holds a member's token for the scan page, the desk and the stocktake, nothing else

An admin joins a phone or a second desk by showing a QR code of the enrolment address with a
one time secret in its fragment, so the camera app that reads it never sends the secret
anywhere; the enrolment page's own request does. The secret is 256 random bits, stored as
SHA-256, redeemable for five minutes, and spent by a compare and set, so two devices with
one photograph get one station between them.

**The token it becomes acts as the member the admin named, on the routes marked
`station_route` and nowhere else.** `auth.get_current_user` accepts a `station` scoped token
only when the matched handler carries the mark, so an unmarked route refuses it with a 401
by default; `backend/tests/routers/test_stations.py` pins the marked set. The marked set is
the scan page's own calls, the circulation desk's three, the stocktake's seven, the catalogue
in the building's two, and a patron's bill, a payment, the yearly card fee, whose amount is
the rule's, a refund, and a receipt; opening a record for
maintenance is not among them, and neither is waiving a fee, charging one by hand or voiding a
receipt or a refund, since each is a judgement recorded against a person. The stocktake's one write to
`books` is a tick that numbers an owned copy carrying no accession number, which never
replaces a number once given. **The bill and the receipt a
station reads name nobody**: no patron name, no card number, no reason and no registration
date, because its bearer
can walk their sequential ids and a card number is what lends at the desk; amounts, dates and
the titles the station may see remain (`routers/fees.py`). **That catalogue is
the public one, never the member's**: `routers/visit.py` reads `Shelf.seen_by_the_public`, so
a station browsing it sees what any reader in the room may, plus where each title stands and
how many copies are in, and nothing that depends on who it was enrolled for. **A Book a station adds is public whatever the request asks**,
because a private row is visible only to the member who added it, and one created at a
shared device is a record that has quietly disappeared.

**A station sees none of its member's private Books**, because it is a shared device at a
counter. The station's token marks the request's database session, and every Shelf built on
that session, the one way a query over Books is written here, leaves them out, so a route or
a serialiser reading through one cannot forget to (`shelf.join_station`). On every marked
route one reads as absent: a 404 by id, and left out of every list, count and match, a copy
count, a tag, a collection, a location or a file it alone carries included. A scan of an
ISBN only a private Book holds adds a public Book. The member's own session still sees them
all.

**At the desk a station lends as its member could**: checking a copy out to any card
number follows the member's admin flag in a household and is every member's in library
mode, and renewing another member's loan follows the admin flag, so a station enrolled for an
admin, or for any member in library mode, is a bearer token that lends for 30 days. It is
refused a copy on an approval collection outright. **It does not check out or
renew a private copy**, which answers the 404 an absent one does. It does take a private
copy's return, since refusing one would strand a book already lent, but only one that is
out and only when no public copy the scan names is: a private copy on the shelf is a 404
there, and a scan naming several private copies out closes the oldest loan rather than
listing them in a pick. That return is the one read past the station
(`Shelf.at_the_desk`), and a test counts its callers. A station enrolled for an admin also
reads a card (`POST /api/loans/desk/card`), which answers the holder's row id and whether
fees are due and nothing else, so walking card numbers there learns which numbers exist and
the row id each names, never whose they are. What is owed is one request further: a station
opens the bill (`GET /api/patrons/{patron_id}/fees`) to take a payment, so it learns the
amount of any patron whose id it names, a card read or not.

**A stocktake a station starts leaves the member's private copies out**: they are not
expected, and a scan of one reads as a code nobody holds. A stocktake the member's own session
started answers a station 404, since its report would list them. **A closed stocktake's frozen
report leaves out another member's copy its starter can no longer see**, so a public copy its
owner later made private does not outlive the privacy rule in somebody else's report.

**It ends at once in four ways**, because the row is read on every request: an admin
revokes it, the station leaves, the member's sessions are ended by a password reset or an
admin, and a restore moves the token epoch. Otherwise it lapses after 30 days. **Showing
and redeeming a code are refused over plain HTTP and under proxy auth**: a phone grants the
camera only in a secure context, a bearer token on a LAN in the clear is anybody's, and
under a proxy the upstream owns identity. `auth.request_is_https` trusts the forwarded
header, so this stops the honest mistake rather than a client determined to send its token
in the clear. Covers of existing Books do not show on a station, since the cover cookie
could not be revoked with the row.

**A device may ask instead of being shown a code.** It asks with no session and gets an eight
character code to show, 40 bits from Crockford's alphabet, and a 256 bit secret it keeps in
memory; an admin types the code on a signed in screen, sees the name, the kind and the address
it asked from, chooses the kind and the member, and approves. **The code alone redeems
nothing**: approving writes a pending station whose secret is the device's, which the device,
polling every five seconds, then spends at its kind's redemption route as it would a shown
code. The poll never answers a token. The code is typed, never picked from a list, so a
stranger's ask is approved only by an admin reading it off that device, and what the device
asked to be is a proposal the admin overrules. An ask lapses in ten minutes, at most twenty
wait at once, and asking, polling and approving share the refusals above. The address is
the one defence against an admin talked into typing an attacker's code, and behind a reverse
proxy it is the proxy's for every ask, so it then distinguishes nothing.

### A Lectern holds a token for the catalogue in the building, nothing else

**A Lectern is the catalogue terminal for visitors**, joined as a `stations` row of kind
`visitor`. Its token carries `scope: visitor` and names no account: `auth.get_visit_caller`,
the dependency of `routers/visit.py` alone, is the only place that accepts it, so every other
route answers it as it answers no token, which `backend/tests/routers/test_stations.py` sweeps
over the app's routes. It reads `Shelf.seen_by_the_public`, like every caller there. Its `sub`
is the admin who joined it, so deleting that admin ends it, but the token never acts as that
admin, so the admin's password reset does not. It ends at once on revoke, on a restore, and
when its 90 day pass lapses, because `stations.expires_at` is read on every request. Joining
one is refused outside library mode, over plain HTTP and under proxy auth, for the station's
reasons. A station's code does not join a Lectern, nor a Lectern's code a station.

**Joining drops whatever session the browser held**, since the code is shown in an ordinary
window and an admin is often signed in there: the session token and account (`setLecternToken`
in `frontend/src/api/mutator.ts`), the cached answers, and the HttpOnly cover cookie, which
the redemption's answer deletes because script cannot.

**A copied token works from anywhere until the Lectern is revoked.** It is a bearer token bound
to no device, so whoever copies it out of the browser's storage reads what the Lectern reads,
from any address, for the rest of its 90 day pass: the catalogue in the building, which may
not be published online. It shares that Lectern's limit, so a copy can spend the 120 a minute
and starve the real terminal. What limits the damage: it reaches `/api/visit` alone, it names
no account and so reads no private book, loan or patron, and revoking the Lectern ends it on the
next request.

### A patron signs in at their own door, and the token reaches that door alone

**A patron account is held by this application in every auth mode**, so
`POST /api/patron/sign-in` never reaches `auth_backends.authenticate`, and it is off outside
library mode, over plain HTTP and under proxy auth. Sign in faces the internet, so its bounds
assume an attacker outside the building.

**The token reaches `/api/patron` and nothing else.** It carries `scope: patron`, a `sub`
naming a `patron_accounts` row and a claim naming its `patron_sessions` row.
`routers.patron.signed_in_patron`, at router level on the session routes, is its one reader;
`get_current_user`, the station check and `get_visit_caller` each ask for another scope and
refuse it by omission. The dependency returns a `PatronSession`, never a `User`, so no member
route can be handed one and no `Shelf` can be built from one. Every other token, a member's
included, is a 401 on the patron routes.

**The row decides, on every request**, so sign out is real: an ended or deleted row refuses the
token at once, wherever a copy of it is. A session ends after 30 minutes unused and 12 hours
after it began; a restore ends every one by the epoch, as it ends every other token; a password
change ends every other session of the account; closing or erasing the account deletes them.
A session bound to a Lectern is refused outright until the device check exists, since trusting
one without its device's token would let a copy work from home.

**The browser keeps the token in the tab's `sessionStorage`, never `localStorage`**
(`frontend/src/api/mutator.ts`), so a reload at home keeps the patron signed in and closing
the tab ends it: a home computer is often shared, and a token in `localStorage` would sign the
next person in at their first visit. Where the browser refuses the write, the token is held in
the page's memory and lasts as long as the page. It is sent with requests under `/api/patron/`
and nowhere else, and it is the only token sent there, never beside or instead of a member's
or a Lectern's, so a member signed in on the same browser lends the patron nothing. A 401 on
any patron route but sign in clears the patron's token alone and leaves a member's session as
it was. The page at `/patron` signs out after 30 minutes untouched, and on use it asks the
server about the session again at most every five minutes, so a session the server ended is
shown signed out at the first touch five minutes or more after the page last asked, rather
than drawn until somebody presses Sign out.

**One answer for every failure.** An unknown name, a wrong password and a patron invited but not
joined are the same 401 with the same body, and an unknown name spends a dummy bcrypt so the
time is the same too. **The counts that rest and hold a name live in the database**
(`patron_sign_in_failures`), since the in process limiter forgets on a restart and a restart is
a reset an attacker can ask for:

| Bound | Effect |
|---|---|
| 10 wrong in a row | the name rests for 15 minutes: a 429, even with the right password |
| 50 wrong since the last success | the name is held until a reset, or for 30 days |
| 100 failures in an hour, sign in and refused invite and reset codes together | the admins are paged once, on every channel the overdue digest pushes on |

Resting and holding are said of a name **whether or not an account holds it**, so a 429 is no
roster. A guess is counted before its password is compared, so a held name is refused with the
right one, and guesses in flight together cannot each pass a check none of them has counted yet.
The page names nobody and runs on a thread of its own, off the request path, so the answer's
timing says nothing about it. Changing the password needs the old one, and a wrong one counts
against the name as a wrong sign in does, so a stolen session guesses no faster than the form.

**A forgotten password is asked for without a session, and answered the same whatever
matched.** `POST /api/patron/reset/request` takes a username or an email address and answers
202 with no body for a held name, an unknown one, an address several accounts share and an
account with no address alike. **The answer comes before any lookup**: the request checks the
address's ceiling and hands the name to a task after the response, which looks it up, issues
the codes, commits and mails, so the request does the same work, and writes nothing, whatever
the name. A failure there, a mail setting included, is a log line and never the answer.

| Bound | Effect |
|---|---|
| One reset mail per account per 15 minutes | a mailbox is not flooded; counted on the codes, in the database |
| 100 reset mails an hour, across the install | none goes past it that hour, and the admins are paged once. A busy small library sends a few an hour, so only somebody asking over many names reaches it; it bounds the mail the form can make the library's own server send |
| 300 requests an hour per address | the route's limiter; high for the join's reason, since behind the proxy every patron shares one address |

A code the patron asked for lives an hour; one from the desk, a week. **Asking changes
nothing the patron holds**: it ends no earlier code, so a stranger who knows a username cannot
keep the patron's desk slip dead. Redeeming any reset ends the patron's other codes and every
session, and lifts the rest and the hold. **A changed password is told to the patron's own
address**, after a reset and after a change while signed in, and to nobody else, so a reset
they did not ask for is how they learn of it; the patron's page says how the password was last
set.

**The due dates feed is a secret address, opened by the patron at home.** A calendar app
cannot sign in, so `GET /api/patron/due-dates/{secret}` takes no session and the secret is the
whole credential: 256 random bits, shown in the one answer that makes it and kept as a SHA-256
on `patron_accounts`, so a database read discloses no address that works. Only the patron
opens, replaces or stops it, from a session that was not opened at a Lectern; a new address
ends the old one, and a password change or reset ends it. An unknown, a replaced and a stopped
address are the same 404. Its events carry the titles of the patron's open loans, so the page
says to keep it private, and the calendar service it is given to reads them too. Our own
request record names the route's template, never the path, so our log never holds the secret;
a reverse proxy's access log may, as it may any URL. Its bounds are in [Rate
limiting](#rate-limiting).

### EZproxy may ask whether a patron is valid, and learns yes or no

**The patron validation door tells a third party one bit about a patron** (owner, Q206):
`POST /api/patron-validation/check` takes a caller's secret and a card number or username and
password, as EZproxy's external script method posts them, and answers `+VALID` or `+INVALID`
in plain text. It serves EZproxy; no other single sign on product is claimed. **A no is one
answer for every reason**: an unknown card, a wrong password, the door resting for that patron
and a lapsed card. Fees at the desk's block answer yes (owner, Q236): they stop borrowing
stock, not reading a licensed database. No name, contact detail, category or reason is ever in
the reply.

**Off unless an admin turns it on**, and only where patron accounts exist: library mode, HTTPS
and not proxy auth (`patron_access.door_open`). Off, the route is a 404.

**Each caller holds its own secret**, 256 random bits made by the server, shown to the admin
once and kept as a SHA-256 in `validation_callers`, so one EZproxy server is withdrawn without
the others and a database read discloses nothing a caller could send. A secret that is no
caller's is a 401. The secret travels in the form body, never the URL, since EZproxy sends no
custom header and a URL lands in access logs.

**A check is a guess at the patron's password and counts as one**, before the password is
compared, but **on a row of the door's own and never on the one the patron's sign in uses**.
A card number is printed on the card and read aloud at the desk, so anybody may know one; on
the sign in's row a stranger at the proxy's login page could hold the patron's own sign in
for 30 days. Ten wrong checks in a row rest the door for that patron, the right password
included, and the door never holds. **Each rest doubles the last** (owner, Q235): 15 minutes,
then 30, 60 and so on, up to 24 hours, read off the wrong checks since the last right answer,
which resets it. A count that has rested is kept 30 quiet days, so waiting out a day's rest
does not reset it. Neither row reads the other, so the worst a stranger does to a patron is a
day without the door.

**What that leaves a guesser**, measured by
`test_a_guesser_at_one_card_is_compared_seventy_times_the_first_day_and_ten_each_day_after`,
which asks at one card as fast as the door allows for three days: **70 passwords compared the
first day and 10 each day after**. The sign in form, asked the same way, compares 50 and then
holds the name for 30 days. A guesser at one card through the door is far below the
deployment's page of 100 failures an hour, which a spray over many cards reaches; every wrong
check counts toward it as a wrong sign in does. A patron's password is refused at the join if
it is among the 10,000 most common, so 10 a day reaches a password chosen outside that list
only very slowly; a library that wants fewer sets EZproxy's own throttle
(`IntruderUserAttempts`) in front.

**One stranger cannot close the door for every patron behind a proxy.** A proxy that sends
the patron's address (EZproxy's `^i`) gives each address, or each IPv6 /64, its own minute,
asked before the caller's, so a source refused there spends none of the caller's
([Rate limiting](#rate-limiting)). The caller's own minute bounds the bcrypt work it can ask
for. A proxy that sends no address has only the caller's minute, which one source can fill.
A refused check is logged with the caller's id and why, and nothing the patron typed.

### SIP2 asks the same question over TLS

**SIP2 is the door's second protocol, not a second door** (owner, Q207): one caller list, one
verdict, one rest per card and one minute per caller over both, so a vendor asking through both
gets no more checks or guesses than through one. Its listener (`backend/sip2_listener.py`)
takes a port of its own and speaks TLS only, 1.2 or later; there is no plain listener, so a
card number and a password never cross in the clear. It starts only when `SIP2_PORT`,
`SIP2_CERT_FILE` and `SIP2_KEY_FILE` are all set, and answers only while its own switch and
library mode are on. **A patron password is always required** (owner, Q261): a request without
one is answered not valid without asking the door, since a card number is a name and never a
credential.

**The login is a caller's name and secret**, and a wrong one, or any line before a login, readable or not,
closes the connection: one login a connection. Every check reloads the caller and compares
the secret's digest the login saw, so a caller withdrawn since, or during, the check closes
its connection rather than answering on, and a reused id never inherits a withdrawn caller's
connection. Only the SIP2 subset is read; any circulation message closes the connection. A
reply echoes the institution and patron identifiers with every line end and field separator
removed, and nothing typed in a password field.

**The listener runs in the app's process**, because the caller's minute and the login window
below are that process's memory; a second process would give every caller a second minute.

| Bound | Value | What it stops |
|---|---|---|
| Connections at once | 16 | the descriptors the listener holds; a slot is taken before the handshake, so half open handshakes count, and a closed connection's TLS shutdown waits on the peer no longer than a handshake |
| Connections at once from one source | 4, an address or an IPv6 /64 | one client with no credentials holding every slot; before a login any line but a good login closes the connection, so a slot is held for at most a handshake and an idle bound |
| Handshake | 10 s | a client that never finishes TLS keeping its slot |
| Idle | 120 s for the next line or for a reply to drain | a silent or unreading client keeping its slot |
| Line | 2,050 bytes with its line end | a client making the listener buffer without bound |
| Connections that end without a login | 10 a minute per source, `ratelimit.LOGIN_LIMIT` in a table of its own | one source spending handshakes and secret lookups, and filling member sign in's table; past it the source's connections close before the handshake |

The secret is 256 random bits and looked up by its digest, so the login window bounds the
work one address costs rather than guessing, which is out of reach. Anything a message raises
closes its connection and is logged by the exception's type alone, since a message from a query
can carry the card number asked about.

### OpenAthens learns a pseudonym and a category, and nothing else

**Experimental: verified against OpenAthens' documentation only.** In library mode an admin
may connect Endpaper to the library's OpenAthens account as an API connector. OpenAthens sends
a patron without a session to `/patron/openathens`; the patron signs in there, and
`POST /api/patron/openathens/session` asks OpenAthens for a session for the signed in patron
alone and answers where to send the browser. The route takes no patron id.

**What leaves** (owner, Q380): the connection's id, a pseudonym of the patron as both its
identifier and its display name, the `returnData` OpenAthens sent, relayed unread, and the name
of the patron's category as the one attribute, or none. Never a name, a card number, an email
or the patron's id.

**The pseudonym is an HMAC SHA 256 of the patron's id under a key Endpaper draws itself**, 256
random bits, sealed at rest as every stored secret is and sent nowhere. So it holds across
sessions, nobody holding OpenAthens' side can count through ids to reverse it, and two
libraries' pseudonyms of the same id never match. **It is never derived from the API key**,
which OpenAthens holds, and a new API key keeps it. **A patron's id is never reused**, since
`patrons` takes `AUTOINCREMENT` and a backup carries the highest id issued, which a restore
onto a fresh database raises the counter past: a reused id would hand a new patron an erased
one's account at OpenAthens, with what publishers keep against it. Two gaps remain, each
handing such an id out once more: a patron erased before the upgrade that added the keyword,
whose id was above every surviving one, and the same patron after a restore onto a fresh
database of an archive taken before backups carried the mark.

**A lost encryption key changes every pseudonym.** A key that cannot be opened reads as
unconfigured, so nothing is sent under it; the next API key saved draws a new pseudonym key,
and every patron reaches OpenAthens as a new account. The settings card warns before that
save.

**The API key goes to OpenAthens' host alone.** The Connection URI must be
`https://login.openathens.net/api/v1/<domain>/organisation/<id>/local-auth/session` exactly,
checked at the save and again before every send, so a URI written some other way sends
nothing. The request goes on a client pinned to public addresses, follows no redirect, waits
10 seconds at most and reads 64 KiB at most. The key travels only as the `Authorization`
header, bound to that origin, and no log line carries the key or the pseudonym. The answer's
`sessionInitiatorUrl` must be https with a host, so the page never follows a `javascript:`
address; it comes only from a verified TLS answer from that host.

**An expired card is refused before anything is sent**, by the validation door's rule; fees
at the desk's block are no bar, for the door's reason (owner, Q236). Each patron starts at
most 30 sessions an hour ([Rate limiting](#rate-limiting)), counted before the outbound call.

**Erasing a patron leaves their pseudonymous account at OpenAthens**, which nobody can link
back to a person once the row and its id are gone here.

### A Readwise token leaves only for Readwise

A member may save their own Readwise access token, so this server can pull their
highlights. **Pull only: nothing of the library leaves.** A GET to `readwise.io` carries
the token as an `Authorization` header, the time of the last pull as `updatedAfter`, and
Readwise's own values handed back to it: the `pageCursor` it gave and the book ids it gave,
as `ids`. No passage, note, title or Book is sent anywhere.

The token is checked with Readwise before it is stored, sealed in `member_logins`, and never
returned by any route: the account answer says only whether one is saved. The header is
attached per request and only for Readwise's own origin (`readwise.Token.header_for`), on
top of the outbound door's refusal to follow a redirect off host. A refused token, a
rate limit and an unreachable Readwise are each recorded as the pull's outcome and shown to
the member, never as a 500.

**An operator holding the recovery phrase and an archive can open every member's token.**
The envelope is sealed with the one deployment key, and its associated data is computable
from the row, so "never returned by any route" is a property of the application and not of
the operator. The same holds for every catalogue login.

**What arrives is private.** Every highlight lands with `is_shared` false, on a Book the
member can see, chosen by an ASIN on exactly one such Book or else by exactly one Book with
the same title and first author. A Readwise book matching none, or more than one, is listed
to the member and nothing is written for it; a private Book of another member is never a
candidate, because the candidates are read through `Shelf.seen_by`. A deletion reported by
Readwise removes the row, shared or not.

### The Google Books API key is never returned

`GET /api/settings` returns a masked preview plus a boolean, never the key. The masking is
**presentation, not storage**. Masking the stored value instead would break every lookup
while still looking correct in the settings screen, which is why a test pins the stored
value directly. The 400 raised when the key is missing does not echo it either.

### The overdue digest is the one path that *pushes* catalogue content out unauthenticated

The overdue digest goes out on a timer with no member behind it and no session on the
receiving end, on any of three channels: a webhook, mail over SMTP, and a Telegram chat.
Two things bound all three.

**It is not the only unauthenticated path, and the distinction is push against pull.** The
published catalogue below answers a request from a stranger; this one hands book titles to
a destination nobody asked. Both exclude private books, in the query rather than by a filter
afterwards, and that is the property they share.

A **fourth** sender exists and is outside this section entirely, which is the point of it:
the in app notice is read by a member holding a session, so it sends nothing out and has a
viewer. `notifications.pushes_outward` is where the difference is decided. Two endpoints
serve it, `GET /api/loans/overdue/mine` for the count and `GET /api/loans/overdue` for the
loans, and both are `notifications.overdue_for_viewer` so the two cannot disagree about
who may see what.

**Private books are excluded, on every channel that pushes**, in the query rather than by a
filter afterwards. Each of the three lands where everyone here reads, so a private title on
one is readable by everyone in it, which is exactly what `is_private` exists to prevent.
The digest reports `skipped_private` as a count and never names one, per channel as well as
once at the top. The owner is still chased in the app, where the overdue view is scoped by
the shelf: per member by default, and widened to every loan on that shelf for staff, and
for every member in library mode. **What widens is which loans a member reads, never which
books they may see**: both arms are built on `visible_to` before either is added, so no
setting in the app lets one member read a private book another added.

**The patron's own mails are the pushing audiences that carry a private book**, because
being reminded of a book you borrowed, or told one put aside for you is ready, is not a
disclosure. Each goes to a patron's own address, about that patron alone. The overdue email
lists their loans: `notifications.due_for_patrons` selects them and `_mail_patrons` sends each
patron their own group, so no message names another patron's or member's loan. The ready
notice lists their pickups on the counter, each with its title and last day to collect it:
`notifications.ready_for_patrons` selects them. The lapsing reminder (`lapsing_for_patrons`)
and the due soon email (`due_soon_for_patrons`) are built the same way, and
`_mail_each_patron` sends all three, each patron their own group. Every subject is a count,
like the overdue email's.
A member's `User.email` is still read by nothing in the reminder path: a member is chased in
the app, and the household digest goes to `overdue_mail_to`.

**Nothing else is in the payload.** One entry per loan: the book's title, the borrower's
username or free-text name, the due date and the days overdue. No ISBNs, no notes, no
member ids beyond the borrower's name, and no private book except in the patron's own mails. The
ready and lapsing notices carry one entry per pickup, the title and the last day to collect
it; the due soon notice one per loan, the title and the due date. The mail
**subject** carries a count and no title, because a subject line is stored unencrypted by
every hop and shows in a notification on a locked phone.

The webhook body is signed with HMAC-SHA256 in `X-Endpaper-Signature: sha256=<hex>` when a
secret is set, over the raw bytes that go on the wire. That authenticates the sender to the
receiver; it is not confidentiality, and an `http://` destination sends book titles in
clear. **Redirects are not followed**, unlike the metadata lookups, because a 302 from the
configured host would send the library's book titles somewhere nobody approved.

### The public catalogue

**The first surface in this application reachable without a session**, off by default,
and the only place five separate rules apply at once. They are enforced in five places on
purpose, because a single check doing all five would be a single check to get wrong.

There is a second such surface, `/sru`, and it answers these same five questions with
the same five answers rather than with five of its own: see [SRU](#sru) below.

| Question | Answered by |
|---|---|
| Is anything published at all? | `settings_store.public_catalogue_is_published` |
| Which **rows** may be shown? | `Shelf.seen_by_the_public`; at SRU and OAI, `Shelf.seen_over(door)`, the same shelf less the record sets closed at that door |
| Which **columns** may be shown? | `backend/schemas/public.py` |
| How fast may a stranger ask? | `ratelimit.public_catalogue_limiter` |
| May a crawler index it? | `middleware.SecurityHeadersMiddleware` |

**Two switches, nested, and the conjunction is enforced on the server.** Library mode
changes what a cataloguer sees and publishes nothing. The publish switch is separate and
means only "an unauthenticated reader may search". `public_catalogue_is_published` reads
both rows, so a publish row left on while library mode is off serves nothing: flipping
library mode back off cannot leave a catalogue public. Disabling a control in a browser is
advice to one client; this is the guarantee. Both are runtime settings rather than
environment variables, because an environment variable takes a redeploy to correct and
that is the wrong property for the switch most likely to be turned on by mistake.

**`Shelf.seen_by_the_public(db)` has no ownership arm at all**, and that absence is the
whole design rather than an implementation detail. `visible_to(viewer_id)` is
`deleted_at IS NULL AND (is_private IS false OR added_by_user_id = :viewer)`, and a public
reader has no id for the second disjunct. A sentinel id was refused: `added_by_user_id = 0`
is a real comparison against a real column and is safe only while no account holds that id,
which nothing enforces, and the leak would be silent and answer 200. The public constructor
is that predicate with the disjunct **removed**, so no value any input can take makes a
private book match, and an authenticated request wrongly routed through it sees *less*
rather than more. `tests/test_shelf.py::TestThePublicShelfHasNoOwnershipArm` pins it two
ways: an AST pass over everything the constructor can call, and an assertion on the
compiled SQL. Neither alone is enough, and both assert the two surviving clauses are still
there, because "the owner column is absent" is also true of a query with no predicate at
all.

**A row filter is necessary and not sufficient.** A public book still carries what the
household paid for it, which room it is in, who added it, whether they will lend it and
whether anybody has read it. So the public payload is a **separate model** rather than
`BookOut` with an exclusion list, and the difference is which way the default falls: an
exclusion list publishes every field somebody forgets to add to it. The rule that decided
each field is that a field is public when it is a fact about the work or about the object
as a catalogue record, and withheld when it is a fact about a member, the household, or
the transaction. A test fails until every field on `BookOut` is classified, so a new field
cannot default to either answer.

**A locally uploaded cover is dropped from the payload**, keeping only an https URL a
metadata source supplied. `/covers/<id>` is served behind `book_for_read`, so publishing
that path would advertise an image a public reader cannot fetch, and serving those bytes
publicly is a new file route with its own authorization rather than a column decision.

**Not published is 404, never 403**, which is the house rule applied where it matters most:
a 403 would confirm to anybody that this deployment holds a catalogue it is withholding.
The item route answers 404 for a book that does not exist, one in the trash and one marked
private alike, so a stranger cannot count through ids to learn how many private books a
library holds.

**Nothing under `/api/public` writes but counts.** Its one POST, `/api/public/visits`,
counts a virtual visit and keeps nothing of the request, and the GETs count a search, a
record opened and an availability answer; there is no PUT, PATCH or DELETE. A count that
fails is rolled back and dropped, so a writer holding the database's lock never turns a
stranger's read into an error. The gate is a dependency on the **router** rather than on
each handler, so a route added there cannot be added without it, and
`tests/routers/test_public.py` names the one POST.

**The visit count is a count of page loads, and a script can raise it** (owner, Q303 A). The
POST takes no body and no header, so a browser sends it from any page without a preflight;
without a check, any site could post a visit from each of its own readers, each from their
own address, past every per address limit. A visit is counted only where `Sec-Fetch-Site` is
absent or `same-origin`, which a browser sets and no page can write. A script sending none is
left bounded by the public rate limit alone, and behind a proxy that limit is one bucket for
the deployment.

**A search that found nothing is held by a keyed digest before its term is kept**
(`search_terms` in `docs/data-model.md`). The digest is an HMAC under `SECRET_KEY`, which is
in the environment and not in the database or a backup, so a backup alone cannot test a list
of names against it. Whoever holds the key can, for a digest's 14 days; that is why a digest
not promoted in that time is deleted. The terms kept are an admin's to read alone.

**`noindex` by default, and it is set in the middleware rather than on the routes.**
Publishing a catalogue and inviting a search engine to crawl it are different decisions.
`SecurityHeadersMiddleware` puts `X-Robots-Tag: noindex, nofollow` on **every** response
this application sends, and the published catalogue paths are what lift it once indexing is
allowed. That direction is the safe one: a response nobody thought about stays out of the
index, and the signed in application is noindex too.

It is middleware rather than a route dependency for two reasons. A header set from a route
dependency merges onto the **success path only**: measured, it was on the 200 and absent
from the gate's 404, the item 404, a 429 and a 500. And a dependency cannot reach the
`StaticFiles` mount at all, so the HTML a crawler actually indexes would never carry it.

`/robots.txt` allows `/catalogue`, the **client** route, and not `/api/public/`. Allowing the
JSON prefix and disallowing everything else would invite a crawler to the one path with
nothing readable at it and bar the two the catalogue is read at. Not a
bare `Allow: /` either, which would invite it into the signed in application where every
path answers 401.

**The published `id` is the insert order, and that is a disclosure.** `order_for` appends
`Book.id.asc()` to every ordering, so the catalogue comes back in acquisition order with no
`sort` parameter at all, and `max(id)` against the number of rows returned gives the count
of rows the shelf withheld: measured on ten rows, three private and one trashed,
`max(id) - count` is exactly 4. It is accepted rather than fixed, because the id is the URL
a record is read at and an opaque public id is a schema change with its own ticket. It is
also why `PublicBookSort` excluding `newest` is a narrower guarantee than it reads: see
`docs/decisions.md`.

### SRU

**The second surface reachable without a session**, and the reason it gets a heading of its
own rather than a line above is that a query language sits between a stranger and the
shelf.

**It does not answer any of the five questions a second time.** The gate is
`routers.public.public_reader`, imported rather than restated, so `/sru` runs the same rate
limit and the same two switches in the same order, and is the same 404 rather than 403.
**A third switch is its own**, `sru_server_enabled`, off by default and read after that gate
by `routers.sru.sru_switch`, so probing it spends the same rate limit. Revision
`f73ebc9f0436` writes it on only where the catalogue was published before the switch existed,
so an upgrade neither narrows nor widens what a deployment serves. It is read together
with the publish state (`settings_store.sru_is_served`), so it cannot publish a catalogue on
its own. Off, it answers the gate's own 404 byte for byte rather than an SRU diagnostic: a
diagnostic would tell a stranger that a catalogue is here and its protocol withheld, and both
gates refuse before the query string is read, so the answer cannot depend on whether a
matching Book exists. Rows are `Shelf.seen_over(PublicDoor.SRU)`, the public shelf less the
record sets whose `sru` switch is off. It is not in
`middleware._INDEXABLE_PATHS`, so it stays `noindex` even on a deployment that has invited a
crawler: an SRU base URL is a machine interface and a search engine holding it gains nobody
anything.

**The column boundary is `marc.py`'s field mapping, and it holds by accident until a test
makes it hold on purpose.** MARC is a richer record than `PublicBookOut`: it has fields for
the shelf mark, the price paid and the acquisition source, and a cataloguer will eventually
want the first of them. `marc.py` reads none of them off a Book, which is what makes reusing it
safe. `tests/test_sru.py::TestTheRecordCarriesNoColumnThePublicPayloadWithholds` is what
keeps it that way, and it asserts it two ways: it puts a distinctive value in every
withheld column of a Book and looks for it in a rendered record, and it reads the writer's
source for the columns it touches at all. **The export's holdings do not cross it**: the export
route builds each item's `852` and `876` values from the rows its Shelf returned and hands them
to the writer, and `marc.record_element`, which the SRU server calls, takes no holdings at all.

**A private book is asserted unreachable per index**, driven from the index registry rather
than from a list, because one unfiltered index is the whole leak and a fixed list is a list
that a later index is not on. `rec.id` is the sharp case: the only term that reaches a
hidden record through it is that record's own id.

**Those arms prove the row filter and say nothing about the term**, which is worth stating
because it looks like they say both. Measured by replacing the whole query compiler with
`true()`: 0 of 36 assertions fail, since a shelf holding one public book cannot tell "the
predicate matched it" from "the predicate matched everything". Privacy holds under that
mutant, so it was never a leak; what was unguarded is a search for something nobody holds
answering with the catalogue. A fourth arm per index asserts that a term matching nothing
returns nothing, and it fails 12 of 12 under that mutant and 10 of 12 under a narrower one.

**And a filter is a read of the column it filters on, one query at a time.** Guarding the
record writer against publishing a withheld column is not enough: an index pointed at the
shelf mark would be an oracle a stranger walks with the row filter perfectly intact. Each
index's predicate is compiled and every `books` column named in
it checked against `PublicBookOut`, which is the shape `TestEveryPublicSortOrdersByAPublishedColumn`
already applies to the ORDER BY, so there is one rule rather than two that resemble each
other.

**CQL is bounded five ways on the parse**, because it is an outside input on an endpoint
anybody can reach: query length, nesting depth, number of search clauses, words in a term,
and masking characters in a term. The nesting bound is checked **inside** the recursion,
since what it exists to stop is a `RecursionError` on `((((...))))` and a check after the
parse runs after the failure. The term **length** bound is the query length bound: a term
is a substring of the query.

**And once on what the parse costs to run, which is a different bound.** Those five bound
how much *structure* a query may hold. They say nothing about what the resulting SQL costs,
and a ceiling counted in `LIKE` occurrences treats the two as the same thing. They are not,
and counting in that unit makes the **cheap** shape look like the worst case. Measured against
3,000 books with 2,000 character descriptions, warm, three runs:

| query, inside every parse bound | comparisons | wall clock |
|---|---|---|
| `dc.description` all, 16 clauses of 8 words | 128 | **2091 to 2284 ms** |
| `dc.subject` all, 8 clauses of 8 words | 64 | **1067 to 1143 ms** |
| `cql.serverChoice` all, 16 clauses of 8 words, over title, author and ISBN | 384 | 584 to 650 ms |
| `dc.title` all, 8 clauses of 8 words | 64 | 91 to 98 ms |
| `dc.title="one phrase"` | 1 | 7 to 11 ms |

The shape with **three times** the comparisons is a third of the cost, because `title`,
`author` and `isbn` are short columns while `description` is bounded on the way in and not
on the column, and `subject` is a correlated `EXISTS` over a join. **That partition is
three ways and it matters twice below**: the column is `Text` and bounds nothing, every
write through a schema is held to 10,000 characters, and a restore inserts through Core and
is bounded by neither. Behind one 120 a minute counter this
document itself describes as closer to a global cap than a per client one, the first row is
about four minutes of work per one minute window from a single address.

So the bound is a **cost budget** of 64 units, spent per column comparison, one unit
for a cheap index and eight for an expensive one, refusing when it runs out. The two
classes are an order of magnitude apart and come from the table above rather than from the
column type: deriving the weight from "the column has no length limit" gets
`dc.description` right and `dc.subject` wrong, since its own column is `String(100)`. The
weight of eight is the dearest expensive index against the dearest cheap one, so that the
worst legal query in either class lands in the same place, about 91 to 141 ms against that
catalogue.

**A bare term costs eleven, because it also reads the contents note.** `cql.serverChoice`
and `bib.anywhere` compare title, author, ISBN and the contents note, which is `Text` like
the description. The row above was taken before the note joined them, so the four column
shape was measured again: the same corpus with a 2,000 character description and contents
note on every book, every word missing so no row stops early, `any`, warm, five runs, on
another host than the table above, so the description rows are beside it for scale:

| query | comparisons | wall clock |
|---|---|---|
| `dc.description` any, 8 words | 8 | 189 to 216 ms |
| `cql.serverChoice` any, 4 words | 4 terms over 4 columns | 105 to 127 ms |
| `cql.serverChoice` any, 5 words | 5 terms over 4 columns | 146 to 152 ms |
| `cql.serverChoice` any, 7 words | 7 terms over 4 columns | 201 to 213 ms |
| the same, 8 words | 8 terms over 4 columns | 208 to 224 ms, and one run of 400 |
| the same, 8 words, every contents note empty | 8 terms over 4 columns | 67 to 71 ms |
| 5 bare words, 1 description word, 1 title word | 7 terms, 64 units | 155 to 207 ms |
| `dc.title` any, 8 clauses of 8 words | 64 | 123 to 132 ms |

A bare word costs 1.04 to 1.18 description comparisons, worst against worst and the run
of 400 aside, so one bare term is 8.3 to 9.4 units at the description's eight; at the bound, 1,000 books with both
columns at 10,000 characters, it is 8.3 to 9.4 again. It is charged eleven, the sum of its
columns' classes, and twelve would admit the same count, so **a query holds at most five bare
terms**, against twenty one when the term read three columns: a phrase under `=` is one term
however many words it holds, and `any` or `all` make each word one. `explain` says the same
count, from the constant that charges it. The worst legal bare queries, five terms alone or
beside a description word and a title word, land at 146 to 207 ms against 189 to 216 for
eight description words, and at the bound at 145 to 211 against 215 to 241.

**The table above was taken at one tag per book, and `dc.subject` is the one index that
dimension moves.** It is a correlated `EXISTS` over `book_tags`, so it evaluates its matcher
once per tag link: measured against 3,000 public books, eight `dc.subject` comparisons are 45
to 56 ms at one tag per book and 624 to 644 ms at forty, while `dc.description` and `dc.title`
stay flat. So a `dc.subject` comparison charges eight at one tag and one more unit for each tag
per book above one, which is what one tag per book measured against a cheap comparison. The
server counts tag links over books on the **public** shelf once per request that names the
index, because the charge reaches the client in a refusal and a count over private books would
publish something about them. A public shelf averaging more than 57 tags per book refuses every
`dc.subject` query, because a single comparison there costs about the whole budget.

All of it scales with the catalogue, which is why it is quoted against a named size rather
than stated as a property of the server.

**And once on what the answer costs to emit, which is the other half of the same budget.**
The bounds above are all about what a query costs to compile and run. None of them says how
many bytes leave, and the response is assembled as one string before it is sent, so the peak
is the document plus the tree it was printed from. What a single request with no session can
ask for is `maximumRecords` rows of whatever the MARCXML writer produces, and at the widest
a write through the API can produce that is **8,885,135 bytes for a page of 50**, measured
rather than estimated. Widest counts three things a member may legitimately post that are
easy to leave out: a heading whose kind is declared, which lengthens
the vocabulary code on every heading, a page of rows declared to be copies of one
title, which share an ISBN and so each carry one at its full length, and the eight online
links a MARC import may keep on a book, each URL at 2,048 bytes as the record writes it. The suite holds the
figure to the byte and with no headroom, and reads it back out of this document, so
widening a column bound or raising the page size fails a test before it reaches a
deployment. A field added to the record fails a different test, which watches the fields the widest
record carries rather than its size; a field fed by a relation that record does not carry
renders nothing and is watched by neither.

**Two things that number is not.** It is not a platform limit: nothing enforces it at
runtime and no deployment was measured against it. And it is not a worst case, because the
restore path is the third part of the partition above: a row inserted through Core is
bounded by nothing, one description of 3,000,256 bytes is already recorded as having reached
a table that way, and this door serves such a row to a stranger at the page size like any
other. Rationing the surface is still the 120 a minute counter, which this document already
describes as closer to a global cap than a per client one.

**The comparison budget is applied on top of the parse bounds and never instead of them, so
it admits nothing the parse bounds refuse**: it is strictly tighter, and what it refuses
beyond them is the whole of rows one to three above. A query naming four indexes, or a
description phrase, is well inside it. Five bare terms are at its edge: they spend 55 of the 64,
and a sixth is refused.

**Masking is supported and that is a measurement rather than a preference.** SQLite's LIKE
does not backtrack the way a regular expression engine would. The figure published here
first was taken on a fixture that could not match at all, `('%a' * 400)` against a 120
character title, which fails at the first position on every row and so never backtracks;
the conclusion was right and the evidence was not.

Re-derived on the worst shape the mask bound admits, which is eight wildcards alternating
with a literal that matches at every position and then one that cannot, so every position
really is tried. Against **3,000 books whose title is 120 identical characters**, warm,
three runs: **12.7 to 13.2 ms in total, 4.23 to 4.40 microseconds per book**. An ordinary
`*a*` over the same corpus is 4.7 to 5.0 ms, 1.57 to 1.67 microseconds per book. Both units
are given because the paragraph is about scanning rows and "per row" would otherwise be
ambiguous with a row of the table above.

So `*` and `?` become `%` and `_`, and the literal text is escaped **first**, so a client
searching for `100%` means a per cent sign. Anchoring (`^`) is refused.

**Every refusal the protocol decides is a 200 carrying an SRU diagnostic**, never a 4xx,
which is what the protocol says and the only thing a client can act on. The gate's two
answers are the exception and stay HTTP: 404 for an unpublished catalogue, 429 over the
rate.

An exception that is **not** a refusal is still a 500, deliberately: it is a defect rather
than an answer to something a client asked for. What is not acceptable is a hostile input
reaching one. `rec.id`, `dc.date` and `startRecord` each take an integer, and one Python
parses but SQLite cannot store would raise `OverflowError` in the driver and reach an
unauthenticated client as `Internal Server Error`. Reading the code does not show that;
driving the running app does, because it is the only instrument that sees the status a
client got. One range at the two integer conversions refuses it, and the boundaries are
pinned at both ends: the negative arm overflows exactly as the positive one does.

**`stylesheet` is refused rather than ignored.** Honouring it would put a client supplied
URL into a processing instruction at the top of the response, so anybody could hand a third
party a link to this catalogue that renders through their XSLT.

**`explain` reports where the server is, and that comes from the `Host` header.** It is
read from the header directly rather than off `request.url`, and that is the security half
rather than a style: Starlette validates the header itself and, when it will not use it,
falls back to `scope["server"]`, which is the address this process is **bound** to. Behind
a reverse proxy that is an internal listen address, and a client sending a malformed `Host`
would be handed it in a document it can keep. Reading the header means the only two answers
are the client's own host and `localhost`.

### OAI-PMH

**The third surface reachable without a session.** It answers the five questions as `/sru`
does, by the same code: the gate is `routers.public.public_reader`, then its own switch,
`oai_provider_enabled`, read by `routers.oai.oai_switch` with the publish state
(`settings_store.oai_is_served`). Off by default on a fresh install and an upgrade alike: its
revision writes no settings row. Off is the gate's own 404, byte for byte. Rows are
`Shelf.seen_over(PublicDoor.OAI)`, the public shelf less the record sets whose `oai` switch is
off, and the only row filter in `backend/oai.py`; `oai_dc` is built from
`PublicBookOut` through `serialisation.books_to_public_out`, so it cannot name a withheld
column, and `marc21` is `marc.record_element`, held by the test named under [SRU](#sru).
`tests/test_oai.py::TestTheRecordCarriesNoColumnThePublicPayloadWithholds` renders a stored
Book with a distinctive value in every withheld text column and looks for each in the response.

**What is new is the deleted record**, because it is the one answer here about a Book that is
not public now. The argument, to check in order:

1. **A tombstone holds a Book id and a datestamp, nothing else** (`models.OaiTombstone`). A
   deleted header carries exactly those two.
2. **A tombstone is written only for a Book that was public immediately before the write.**
   `harvest.py` asks `Shelf.seen_over(PublicDoor.OAI)` for the ids before and after each flush and
   each bulk statement, rather than reading `is_private` or `deleted_at` itself, so a Book that
   was always private never gets one, and its id answers `idDoesNotExist` exactly as a free id
   does. `tests/test_harvest.py::TestEveryRouteOutOfThePublicViewLeavesATombstone::test_a_book_never_public_leaves_none`.
   **Public here means not private, not trashed and in no record set closed to OAI, whatever
   the publish state**, so a Book
   could leave while nothing was published. That is why the next rule exists.
3. **No tombstone is written before the provider first answered a request** (the
   `oai_first_served` setting, written by `routers/oai.py` on the first request it serves, the
   owner's decision): a Book that left before then could have been seen by no harvester.
   After it, every departure is tombstoned, whether or not the switch is on at that moment,
   since a harvester may still hold the record. A restore keeps the earlier of its own moment
   and the archive's. `tests/test_harvest.py::TestNoTombstoneBeforeTheFirstRequestServed`.
4. **A Book that returns loses its tombstone** and its datestamp moves, so the live record and
   a deleted header for one id are never both served.
5. **An id is never issued twice, a restore included.** A restore brings Books with their ids
   but not the id counter, so `harvest.wholesale` raises the counter past every tombstone;
   otherwise the next Book on a fresh database could take the id of a record purged before the
   backup, and a harvester's record would silently become another work.

**What a header says that the JSON catalogue does not: a day.** Every datestamp is served to
the day (`Identify` advertises `YYYY-MM-DD`), the day a record last changed or left. A record
never edited carries the day its Book was added, which `PublicBookSort` withholds from the
JSON catalogue. The owner accepted that disclosure and chose the day over the second to
narrow it. An upgrade stamps every existing Book with the one moment of the upgrade, never
its `added_at`.

**Every path out of the public view, and what covers it:**

| Path | How it is written | Covered by |
|---|---|---|
| Trash | ORM, `deleted_at` set | the flush events |
| Made private, one or in bulk | ORM, or a bulk `UPDATE` through the session | the flush events; the `do_orm_execute` event |
| Purged from the trash | ORM delete | tombstoned already, when it was trashed |
| A merge's losing copy | ORM delete of a public Book | the flush events |
| A restore from backup | bulk statements under `harvest.wholesale` | public ids before against after, once |
| Library mode, publishing or the switch off | settings | the whole endpoint is 404 |

**What neither event sees**: SQL written as text, and a statement run on a bare `Connection`.
`tests/test_harvest.py::TestNothingWritesPastBothDoors` reads the application tree for a
literal text write to the harvested tables, for driver SQL, and for a `connection()` or
`connect()` call outside `harvest.py`, the migration runner and the database creation
script; it does not see a `Connection` reached by another name. Migrations are outside it, and a migration that changed published
values would leave datestamps unmoved, never publish a row. A bulk `INSERT` into a child table
stamps the Books its rows name, and one whose Books its parameters do not name, an `INSERT`
from a `SELECT`, is refused.

**The resumption token cannot widen a harvest.** It is base64 over the format, the window and
the last id served, each of which a caller may ask for in a fresh request; the row filter and
the page size are the server's and are not in it. The window travels as whole days, and the
query compares each bound as the start of its day whatever built it, so a forged token cannot
bisect a day to recover a datestamp to the second. Anything not exactly that shape is
`badResumptionToken`. Every argument is read against a closed syntax, printable ASCII within
256 characters, before anything is looked up, so `<request>` echoes only accepted values, and
`badVerb` and `badArgument` echo none. `Identify` names the application and the repository
contact address an admin stored for it, never a member's; the switch cannot be stored on
without one.

### The OpenURL link in

**A surface reachable without a session**, and the only one that answers with a
redirect. `GET /openurl` hangs off a router carrying `routers.public.public_reader`, so it
spends the catalogue's rate limit and answers the gate's own 404 while nothing is published.
It reads a DOI, an ISBN and a title in the OpenURL 1.0 keys and the 0.1 spellings
(`openurl.referent`), each within a bound past which the value is not read, and narrows
`Shelf.seen_by_the_public` by each in that order, one row per title: one title is a 303 to
`/catalogue/<id>`, several a 303 to the catalogue's search, none the same 404, so a private book
and a missing one are one answer.
**No value reaches the `Location` header as the request sent it**: it holds an id, the ISBN as
`isbn.parse` rewrote it, or a matching title as stored, percent encoded.
`tests/routers/test_public_openurl.py`.

**What it tells a stranger that the JSON catalogue does not: that a public record carries a
DOI.** `PublicBookOut` withholds identifiers so a public shelf does not name the stores a
house buys from; a DOI names a registration agency rather than a store, and it is asked for by
value, never listed.

### Telegram's host is a constant, and SMTP always verifies

**`api.telegram.org` is not configurable**, and that absence is the control. The webhook
posts wherever an admin typed; this posts where the app chose. A host setting would give
that property away and buy nothing, since a different host would not be Telegram.

The **bot token is a path segment** in every Telegram call, which makes the request URL a
secret and makes a token containing `/` or `..` a way to choose the method being called.
It is matched against `<digits>:<secret>` before it reaches a URL, and the failure log
names `api.telegram.org` rather than the URL. No sender failure logs an exception's own
message, except a refusal's, which is one of the app's own sentences naming a field and never
its value: `httpx.HTTPStatusError` renders the request URL. The log gets the type and, for a
failure the code does not anticipate, the frames where it was raised. A failure outside the
senders belongs to no channel, and is still logged by the hourly ticker with its whole
traceback.

**The SMTP TLS context is built in `mailer.send` and takes no parameter.** There is no
setting, no environment variable and no request field that relaxes certificate or hostname
checking, which is what makes "verification cannot be switched off" a property rather than
a default. Three configurations are refused before a socket is opened: a password with
neither STARTTLS nor implicit TLS, which would put a household's mail credential on the
wire in the clear; both TLS flags at once, which is two protocols on one socket; and an
address carrying a newline, which is header injection into `From` or `To`. A server that
does not offer STARTTLS when STARTTLS was asked for fails rather than continuing in the
clear.

**Both new credentials join the masked set.** `MAIL_PASSWORD` and `TELEGRAM_BOT_TOKEN` sit
beside the Google Books key and the webhook secret in `settings_store.SECRET_KEYS`, and a
test walks that set rather than naming fields, so a fifth is covered the moment it is
added. `MailConfig.password` is `repr=False` for the same reason: a frozen dataclass prints
every field, so one `logger.exception` would put the mail password in a log.

**A database error never names the parameters it bound.** Every engine the backend builds
sets `hide_parameters`: the application's, the one migrations run on and the database setup
script's, and a test refuses one that does not. A statement error otherwise renders every
value it bound. Measured before it was set: a settings save that met a held lock logged the
bot token, and two first writes of one key logged the mail password.

**That does not reach the driver's own message**, and on Postgres the message can quote the
data: a unique violation names the conflicting value ("Key (email)=(...) already exists"),
and a CHECK or NOT NULL violation the whole failing row, which pg8000 renders. So the two
places that log an unexpected database error, the 500 handler and the hourly ticker, log
its types, the constraint it broke where the driver names one, and the frames, never the
message. SQLite's messages name columns rather than values, and are left out the same way.
An error that quotes one is treated the same: SQLAlchemy's `PendingRollbackError`, raised by
the next use of a session after a failed flush, wraps no driver error and carries the flush
error's whole text in its own message, so it is logged by its type alone. The cost is that a
database error in the log does not show what it failed on. Two still reach the log whole:
one that arrives chained to another exception, logged through that one's traceback, and one
raised after a response has started, such as part way through a streamed export, which the
server logs as well.

**`MAIL_DEBUG` is deliberately not honoured**, though it is one of the eight standard
`MAIL_*` names this app reuses. smtplib's debug output writes the AUTH exchange to stderr,
so supporting it would be a supported way to print the mail password into the container
log.

### The database connection verifies nothing by default, and says so when it downgrades

**SQLite is the default and opens no socket at all**, so this is a property of choosing
Postgres rather than of running Endpaper. It is written here because the section above
offers the SMTP path as this project's standard, and the database URL's default does not
hold to it.

**It is not the only outbound door that can be cleartext, and this is a pointer rather
than a closed list.** The webhook's `http://` destination is beside the notification
channels; the household OPDS feed's `Authorization: Basic` is under `## Known limits`; and
the two catalogues that answer only over plaintext and only to an authenticated request are
under `## Catalogue requests`, which is the only one of the three whose host an operator
cannot move: the other two are addresses somebody chose, and a seeded catalogue's is a
module constant.

Pointed at a server, `DATABASE_URL` carries a password. **`DATABASE_SSL_MODE` decides how
much is checked**, in libpq's own vocabulary, and `database.py` is the one place a name
becomes a TLS context. Nothing in `DATABASE_URL` can reach it: `connect_args` is the only
channel an `SSLContext` arrives through, and SQLAlchemy's pg8000 dialect copies the URL's
query string straight into the driver's keyword arguments. So an `?sslmode=` there is not
ignored and is not honoured either: `pg8000.dbapi.connect` has no such parameter and raises
`TypeError: connect() got an unexpected keyword argument 'sslmode'` on the first connection.
Driven 2026-10-01. **That is the better outcome and it is why the wording matters**: a
deployment that spells the mode in the URL finds out at the first connection rather than
believing it took.

| mode | TLS attempted | server declines | certificate | hostname |
|---|---|---|---|---|
| `disable` | no | n/a | n/a | n/a |
| `prefer`, the default | yes | **cleartext, and a warning in the log** | not checked | not checked |
| `require` | yes | connection refused | not checked | not checked |
| `verify-ca` | yes | connection refused | checked | not checked |
| `verify-full` | yes | connection refused | checked | checked |

`allow` is libpq's sixth name and is deliberately absent rather than approximated: it means
cleartext first and TLS only on insistence, and the driver sends the SSL request before
anything else or not at all. An unrecognised name is a startup failure, as is either
setting beside a URL that is not Postgres: a TLS setting that cannot be honoured is how a
deployment comes to believe it is encrypted.

**The default is weaker than this project's SMTP standard, and the gap is the owner's
call rather than an implementation gap.** `prefer` is exactly what this connection did
before the setting existed, so no deployment's posture moved on the upgrade that added it.
A self hosted Postgres is overwhelmingly a container on the same network with no
certificate at all, so the mail module's posture as a default would refuse the ordinary
deployment. What the ruling closed is the silence: under `prefer` the server declining the
upgrade is logged, once per connection the pool opens, naming the modes that would refuse
it instead.

So under the default the password is still exposed to anyone who can answer for the
address, and the traffic to anyone on the path. **Set `DATABASE_SSL_MODE=verify-full`, or
keep the server on a network you trust.** `verify-ca` and `verify-full` need the CA inside
the container, at `DATABASE_SSL_ROOT_CERT`, and that file **replaces** the image's trust
store rather than adding to it, which is libpq's behaviour for `sslrootcert` and the right
one for a certificate you issued yourself.

### The directory connection verifies when it is encrypted, and refuses to start when it is not

Under `AUTH_MODE=ldap` every sign in sends the member's password to the directory, and the
search before it may send the service account's. So this connection is held to the SMTP
standard above rather than the database's default.

**Over TLS the certificate and the host name are always checked**, whether TLS comes from
an `ldaps://` URL or from `LDAP_START_TLS=true`, and nothing turns that off. The check is
the standard library's default context, run in the handshake, so a directory presenting a
certificate it cannot vouch for receives no bind at all. ldap3, the client underneath,
checks neither by default. A self signed or private CA goes in
`LDAP_CA_FILE`, which **replaces** the image's trust store rather than adding to it, as
`DATABASE_SSL_ROOT_CERT` does. A CA file that is missing or holds no certificate fails
startup naming the setting, and so does one beside a connection with no TLS, where it would
never be read.

**Two certificates a looser client accepted are refused.** One whose subjectAltName lists
DNS names but not the host in `LDAP_URL`, such as a certificate for a public name dialled by
a cluster internal one: the standard library reads the subject's common name only when the
subjectAltName lists no DNS name, so the common name cannot rescue the match. And one that
fails Python's strict X.509 checks, on by default since 3.13: a home made CA whose
certificate carries no key usage extension or no subject key identifier, or a server
certificate with no authority key identifier. Both show up in the log as a failed
connection to the directory, and the remedy is to reissue the certificate, not to relax the
check.

**StartTLS fails closed.** When the directory declines the upgrade, or the client reports
that it did not happen, the connection is dropped before the bind, so no password is sent in
the clear on the connection that asked for encryption. What does go out first, before the
StartTLS request, is the client's anonymous read of the directory's root entry and schema,
which carries no credential.

**Without TLS the app refuses to start unless `LDAP_ALLOW_CLEARTEXT=true`.** An anonymous
search is no exception: it sends no service password, but the member's bind after it sends
theirs. Whether a URL is encrypted is the LDAP client's own reading of it, so a host with no
scheme is cleartext too. The setting exists for a directory on a network the operator
trusts, and it is named so that a deployment running in the clear has said so.

| `LDAP_URL` | `LDAP_START_TLS` | starts | certificate and host name |
|---|---|---|---|
| `ldaps://` | either | yes | checked |
| `ldap://` | `true` | yes | checked; no upgrade means no bind |
| `ldap://` | `false` | only with `LDAP_ALLOW_CLEARTEXT=true` | n/a, cleartext |

**A referral is not followed.** ldap3 follows one by default and binds to the host it names
with the service account's credentials, over a connection whose TLS it builds itself: in the
clear when the referral names a plain `ldap://` host from an `ldaps://` connection, and with
no certificate check at all after StartTLS. None of the checks above would reach it. So a
search answered with a referral finds no member, the login fails, and the log counts the
referrals and names each by its host alone, since a referral URL carries a DN. A directory whose user
base lives on another server is reached by pointing `LDAP_URL` at that server.

### The webhook URL is an admin-to-admin capability, and a blocklist would not fix it

An admin can point it at an address inside the cluster, and a request will be made to it
from the app's own network position. That is real, and it is the same class of capability
as restore, which replaces every account in the database: an admin is already trusted with
the library.

A blocklist of private ranges is deliberately **not** implemented here. A check before
DNS resolves is no control, since a name answering with `127.0.0.1` passes it; it means
something only repeated at connect time, and **that repetition exists in the tree**, as
`fetch.pinned_client`, which resolves, classifies the address and connects to that same
address. So this door has no address policy not because one is impossible but because **nobody
has decided which one**. A household's own ntfy or Gotify is on the household's network, so
the policy that fits a typed catalogue host would refuse the ordinary case here, exactly as
it would at the OPDS door. That is an owner's decision rather than an implementation gap. What
is enforced meanwhile is the scheme, `http` or `https` only, at the point the URL is saved and
again before every send.

The failure log names the **host** and never the URL. Slack, Discord and every "post here"
integration put the credential in the path or the query string, so logging the destination
is how a secret reaches a log aggregator.

## Rate limiting

**One counter per row below, for five different reasons**, except that login and switch
share one. `tests/test_ratelimit.py::TestTheRateLimitTableInTheDocsIsTheModule` counts the
names `backend/ratelimit.py` binds to a limiter, pins them against a parse of the limiters
that module constructs, and counts this table's rows against them, so a counter added
without a row here is a failing test rather than a stale table.

| Route | Limit | Keyed on | Why |
|---|---|---|---|
| `/auth/login`, `/api/patron/sign-in` | 10 / min | username + address | Bounds guesses at a token. **One counter, two doors**: a patron's key carries `patron:`, so it never shares a window with a member's, and there it bounds work, not guessing: the rest and the hold that *A patron signs in at their own door* describes are counted in the database and survive a restart |
| `/auth/switch` | 10 / min | username + address | The same counter: a password check that returns a session on another account |
| `/auth/register` | 5 / hour | address | Bounds account creation |
| `POST /api/stations` | 5 / min | admin | Bounds how many live station codes a held session can put into the world |
| `/api/stations/redeem`, `/api/visitor-devices/redeem` | 10 / min | address | **Two doors, one counter**, a station's and a Lectern's. The secret is 256 random bits, so this bounds database work, not guessing |
| `POST /api/devices/ask` | 120 / hour | address | A device asking an admin to join it, with no session. The bound that protects the install is the other one: twenty asks waiting at once, each lapsing in ten minutes, past which an ask is a 429. This figure is the hour of asks that cap admits, so one address can always reach it, and it bounds an address knocking at a full cap. Behind a reverse proxy the address is the proxy's, so this is then the whole library's figure: a setup day never meets it, and a stranger who spends it blocks asking, not showing a code, for up to an hour |
| `POST /api/devices/poll` | 120 / min | address | A waiting device polling every five seconds. The secret is 256 bits, so this bounds database work for about ten devices behind one address |
| `POST /api/devices/waiting`, `POST /api/devices/approve` | 10 wrong codes / hour | admin | **Only a wrong code counts.** The code is 40 bits and lives ten minutes, so this is what stops a held admin session walking the code space |
| `/api/imports/*` | 3 / min | username | `/csv` writes thousands of rows in one transaction, holding the single SQLite writer against the library. `/preview` writes nothing and is limited for the other half of the cost: parsing a 5.02 MB, 20,000 row export is 3.081 seconds of CPU, measured, and `MAX_UPLOAD_BYTES` caps the body without capping the rate. One window covers both, so the ordinary flow of a preview then an import spends two of the three |
| metadata lookup, search, refresh, enrich, free online copy | 60 / min | username | A free online copy lookup, `GET` or `POST /api/books/{id}/open-access`, asks Crossref and, once an admin set its contact address, Unpaywall; Crossref's public pool takes one request a second, so two members asking at once can be answered 503, as can a member asking while an admin's run over the library (`/api/open-access/run`, admin only, one book a second and outside this limit) is going. A search asks every search source at once, and a lookup can reach any lookup source, the first two at once and the rest in turn until one answers; nine are asked only about ISBNs in their own registration groups, all `978` groups and no group in two remits, so in the default order a `978` ISBN whose group this build can name reaches eleven at most, while a `979` ISBN, or one whose group it cannot name, can reach every one. Either then reaches every catalogue an admin picked from the registry, asked last on any ISBN the rest missed; their own limits are unmeasured, so this limit is what bounds them. Each of the four Z39.50 catalogues a lookup reaches puts a search again at most twice when the catalogue refuses it as a temporary error, and three of them search once more, with the ten digit form, when the first search misses, so one of them takes at most six searches on one connection. These count catalogues, not requests: a catalogue may take more than one request to answer. This library runs or pays for none of them. One is stricter than this limit: the Slovak National Library closes a connection once about eight have arrived from one address within a minute, and that is per address, so the members together reach it, through every lookup, refresh and enrichment of a `978-80` book, a `979` one or any whose group cannot be named, that the leading pair misses; faster than that, which this limit allows, some lookups report it unavailable rather than the book missing |
| `GET /api/books/authors/authority`, `POST /api/books/authors/identifiers`, `GET /api/books/authors/wikipedia` | 10 / min | username | **Three paths, one counter**, because all three reach an authority service on a member's behalf; sharing it means a member reloading the authors page cannot also spend the confirmation budget. Sized for the search rather than the confirmation: the supplier's published figures are 6,000 simple lookups a minute and **30 complex searches**, and this counter cannot tell the two apart, so three members searching flat out at ten each are exactly at that thirty. **Which of the two is "more expensive" depends on the unit, and this row has stated it in the wrong one twice.** Since 2026-08-28 a confirmation is one lobid request, four to Wikidata and up to three to VIAF, and since 2026-11-18 one to the Biblioteca Nacional de Portugal where the person has a Portuguese number: **9 requests, about 1.08 MB, four hosts**; where VIAF produces no cluster, six more Wikidata calls replace the VIAF ones rather than joining them, so the ceiling is **15 requests** and the bytes fall, the six measuring 1,942 together. A lookup reaches three hosts and no VIAF, four on a library mode miss (a stored number reaches its one file and Wikidata), and is the **larger of the two in requests**: its name search branch is one lobid request, one to the Library of Congress name authority file (two where the gateway's session has gone cold) and 2 Wikidata requests per candidate, each file capped by `MAX_CANDIDATES`, so **23 requests and about 130 KB**, the name authority file's page measuring up to 80,603 bytes on 2026-11-16; its resolve branch is a full `resolve` per stored identifier under the same cap, so **25 requests and about 93 KB**. **ORCID is the fourth host, asked by name only in library mode and only where both files answered and found nobody**, so its people never sit beside theirs: one request, at most 1,037 bytes over four names measured 2026-11-16, plus 2 Wikidata requests per candidate, so **a miss is at most 14 requests** and the ceilings above stand; a stored ORCID resolved is one ORCID request and two Wikidata requests each, at most 15. **The Biblioteca Nacional de Portugal is the fifth host, asked on a lookup only for a stored PTBNP number with no GND, LCNAF or ORCID number beside it**: one request per number, at most 2,901 bytes over 20 records measured 2026-11-18 and capped at 65,536, plus two Wikidata requests each, so at most 15 and about 20 KB. The BNP publishes no figure to size against. ORCID publishes 12 requests a second and 25,000 reads a day per address for its anonymous tier. The second figure is reachable, and this counter is not sized against it: one library mode member searching misses flat out at this ceiling spends 14,400 a day, so two do not fit, and one member resolving stored ORCID iDs flat out spends five per call, 72,000 a day, nearly three times the figure alone. ORCID refusing then reads as ORCID unavailable, which costs the fallback and nothing the two national files answer. The name authority file is on the Library of Congress catalogue's own gateway, which has no published figure this row is sized against. At ten a minute that is up to 250 outbound requests for lookups against 150 for confirmations. **In bytes the comparison inverts**: a confirmation is about 25x a name search and 12x a resolve, because the VIAF fallback record alone can be 781,687 bytes. **The third path is the one to read before re-sizing this, for two reasons this row did not previously have to state.** It is the first consumer of this counter that fires on a **page render** rather than on a deliberate act, so it is spent by navigation rather than by intent; and it spends the whole of that budget at **Wikidata**, which this row is not sized against, while the 30-complex-search figure above is lobid's. It is at most 10 requests per call (five filtered, five unfiltered), so a member with 201 or more confirmed authors reaches 100 Wikidata requests a minute at this ceiling, against a measured tolerance of roughly 50 `wbgetclaims` in two minutes from one address. The resulting 429 is not seen by the reader: it degrades to a link to the Wikidata item, and it lands on the confirmation path as well, silently, because both routes reach Wikidata from one address. The shared counter is what **bounds** the combined spend rather than what causes the collision, so splitting it raises the total and makes the collision more likely, not less. A client is expected to cache: Endpaper's own asks once an hour per locale and not at all for a library that has confirmed nobody. Totals measured live 2026-08-28; the per-call figures are in `backend/authority.py` and are not repeated here so they cannot drift against it. VIAF publishes no figure to size against, and serves no `robots.txt` |
| `POST /api/books/covers/backfill` | 6 / min | username | One run fetches up to a hundred images from the same services the metadata limit protects, and it is the call a member would press twice while the first is still running |
| `POST /api/books/identifiers/backfill` | 6 / min | username | One run resolves up to fifty Google Books volume ids, one request each, so this is the only counter here whose ceiling is a **bill** rather than somebody else's patience, and the bill is stated rather than left as a word: `MAX_IDENTIFIER_BACKFILL` 50 x 6 a minute is **300 metered volume requests a minute per member**, five times what `METADATA_LIMIT` can spend at the same supplier, against one key the household pays for. **The set does not drain on its own**: a book Google has no volume for is written nothing, stays a candidate, and the cursor returns to 0 at the end of the library, so the run repeats indefinitely by design. **Its own counter rather than the metadata one**, because the two are different units: one metadata call is one book and one call here is fifty, so sharing the sixty a minute would let a backfill exhaust the counter scanning a barcode depends on. **Its own counter rather than the cover backfill's**, though the number is the same: that one answers to two free image services and this one to a metered key, so they would move for different reasons |
| `GET /api/public/books`, `GET /api/public/books/{id}`, `GET /api/public/books/{id}/availability`, `GET /sru`, `GET /oai`, `GET /openurl` | 120 / min | address | The fourth reason: this is the published catalogue, so it is the first surface a stranger can reach. **It is no longer the only counter here whose caller holds no session**, and that sentence stood in this row until account recovery arrived beneath it; it is the only one that serves catalogue rows to such a caller. **Keyed on the weakest key in the module**, because there is no username to key on and `X-Forwarded-For` is not trusted, so behind a proxy this is closer to a global cap than a per client one. 120 a minute is far above a person turning pages. **It does not stop a bulk copy of the listing and is not meant to**: `MAX_PAGE_SIZE` is 200, so a 3,000 record catalogue is 15 requests, and a published catalogue is a public document. What it bounds is the record by record read, one request per book (two where availability is shown), which is where the per query cost is and which is the path an indiscriminate crawler takes. **One counter for every public path, not one each**, because there is one published catalogue and a harvester and a browser reading the same records should not have two budgets between them. **Availability says whether a book is out now, and polling shows when that changes**: a stranger asking about one record repeatedly, which this limit allows twice a second, learns when it went out and came back, though never when it is due back or who has it. The owner accepted availability on that basis; the due date is where the line was drawn |
| `/api/visit/*` | 120 / min | Lectern, station or member | The public catalogue's figure for its reason, keyed on the device or member and **never the address**: every Lectern in a building sits behind one NAT address, and an address key would let one busy terminal starve the rest |
| `/auth/reset/request`, `/auth/verify/request` | 5 / hour | address | The fifth reason, and both of these rows are it: getting back into an account, from a caller who by definition holds no session. One budget across both routes, because they are the same act (ask for a one time code to be produced) and splitting it would let a caller spend five of each. **Charged on the address so a botnet cannot queue a hundred requests against one member** |
| `/auth/reset/request`, `/auth/verify/request` | 5 / hour | account | The other half of the same charge, and both halves are needed: an address limit alone leaves one address free to work through the roster slowly, one member at a time. **The key is caller chosen, so this is a denial of service on recovery**, stated rather than argued away. What bounds the damage is that the thing being rationed is already bounded: at most one live request exists per account however many times it is asked for. **The wider residual, stated because it is a property of this window rather than of the key**: the limiter refuses a key it has never seen once its table is full rather than evicting a live one, so 4,096 distinct account keys held live deny recovery to every account not already tracked, for an hour. Filling them takes 4,096 requests across about 820 addresses at five each. Refusing rather than evicting is still right, because every eviction policy lets an attacker choose which key leaves |
| `/auth/reset/redeem`, `/auth/verify` | 10 / hour | username + address | Guessing a one time code. The code is 60 bits, so the keyspace is not what is doing the work here and this is: an approved reset code lives one hour. Keyed like a sign in rather than on the account alone, because an account-only key would let anybody lock a member out of the recovery they had just been granted |
| `/api/patron/join` | 300 refused codes / hour | address | A patron guessing an invite code: 60 bits against a seven day life, so the keyspace bounds guessing and this bounds the work. **Only a refused code counts**, and the ceiling is high: behind the proxy patron accounts need, every patron shares one address, which a low ceiling would let any stranger hold shut for the whole library. Keyed `patron:<address>`, so it never shares a window with a member's code tries |
| `/api/patron/sign-in` | 300 failures / hour | address | One password sprayed over many names, which the per name rest and hold never see. **Only a failure counts**, for the join row's reason: behind the proxy every patron shares one address, so a correct sign in spends nothing. It bounds one address's bcrypt work and guesses; a spray from many addresses meets the common password list and the page at 100 failures an hour, which fires first. Keyed `patron:<address>` |
| `/api/patron/reset/request` | 300 / hour | address | Every request counts, since no answer says whether one matched. High for the join row's reason: behind the proxy every patron shares one address. It bounds one address's work; a mailbox is bounded by one reset mail per account per 15 minutes, and the install by 100 reset mails an hour, both counted in the database (*A patron signs in at their own door*). Keyed `patron:<address>` |
| `POST /api/patron/requests` | 20 / hour | patron | Every ask counts, filed or refused. Each filed ask takes a copy off the shelf, or a place in its queue ahead of everybody who asks later, until the desk or the patron closes it, so this bounds asking and withdrawing in a loop, which the live request limit alone does not. Four times the default terms' five live requests (copies put aside and places in a queue alike), so a patron filling that limit and meeting a refusal or two reads the limit's own words rather than a 429. The figure is fixed, not read off the terms: under a limit of twenty or more a patron meets the 429 first and fills the limit over more than an hour. Keyed `patron:<id>`, never the address, for the join row's reason. Withdrawing is not counted |
| `POST /api/patron/list` | 120 / hour | patron | Every add counts, an idempotent one too. The list's bound of 500 titles caps what is stored, not how often, so this bounds keeping and removing in a loop, a commit each. Its own counter, not the request limit's: keeping a title takes nothing off the shelf, so a patron browsing may keep many more than twenty an hour without losing an ask. Keyed `patron:<id>`, never the address, for the join row's reason. Removing is not counted, since each removal needs an add first |
| `POST /api/patron/reports` | 5 / hour | patron | A signed in patron reporting a problem with a record. **Every report counts, before any lookup.** Each stored one is a row staff read and clear by hand under the Maintain page, with no age prune, so this bounds how much one patron can put in that list; five an hour is a patron going through a shelf of mistakes. Keyed on the patron, so patrons sharing the proxy's one address never share a window |
| `POST /api/patron/openathens/session` | 30 / hour | patron | A signed in patron starting an OpenAthens session. **Every ask counts, before the outbound call**, sent or refused. Each is one POST to OpenAthens under the library's own API key, and OpenAthens may throttle or suspend a key that is looped, which takes OpenAthens away from every patron. A session lasts hours and a patron reaches the page a few times a day, so thirty is generous. Keyed `patron:<id>`, never the address, for the join row's reason |
| `POST /api/patron/suggestions` | 5 / hour | patron | A signed in patron suggesting a title to buy, from home alone. **Every suggestion counts, stored or refused.** Each stored one waits on staff under the Maintain page, with no age prune, so this bounds how much one patron can put in that list, as the row above does for reports. Keyed on the patron, for the same reason |
| `POST /api/visit/requests` | 30 / 15 min | Lectern | A card number typed at a Lectern to ask for a title (Q131). **Every ask counts, before any lookup**, so the count says nothing about the card. Keyed on the device for the `/api/visit/*` row's reason: thirty in a quarter hour is a queue of visitors at one screen, not a script |
| `POST /api/visit/requests`, per card | 5 / hour | the number typed, as a keyed digest | **Keyed on the number whether or not a patron carries it**, so a refusal here reads the same for a held card and an unheld one. It bounds what a stranger holding a known number can file in its holder's name. The holder is mailed every one where mail is set up and they have an address, and a refusal is kept on their record. A digest keyed with a secret made at start, never the number nor a bare hash of it, which eleven digits would let anybody invert; the table and the key live as long as the process |
| `POST /api/visit/requests`, unknown numbers | 10 / hour | Lectern | **Every ask counts at the door, before any lookup, and is given back once a patron is found to carry the number**, so asks sent together count while in flight and the answer and its timing are one for every number. The tenth unknown number closes the typed door at that Lectern for one whole hour from that moment, clears the count and pages the admins once; while closed, every ask is answered one 429 with one `Retry-After`, whatever was typed and whenever. It bounds guessing: ten an hour at ten thousand cards among a billion minted numbers find one about once in ten thousand hours. It does not bound a dense legacy range, where guesses hit and count nothing here: the next row does |
| `POST /api/visit/requests`, typed filings | 20 / day | Lectern | **Every ask whose number a patron carries**, whatever it then files (Q292), counted at the door and given back for a number nobody carries. The twentieth closes the typed door at that Lectern until the next midnight in the library's time zone, or UTC's where none is set, and pages the admins once, with the same 429 as the row above, so the answer never says which count closed it. It bounds what a script reaches filing in strangers' names from a dense legacy range (Q159), where each holder's mail arrives after the copy is set aside |

| `POST /api/patron/contact/email`, `.../confirm` | 10 / hour each | patron | A signed in patron changing their email address: each ask mails a code to an address they typed, and each confirm guesses at that code. Ten an hour leaves room for a mistyped address or code. The ask also takes the current password, counted against the name as a password change's is. Keyed `ask:<id>` and `confirm:<id>` |
| `GET /api/patron/due-dates/{secret}` | 300 / hour | account | A calendar app fetching a patron's due dates feed, with no session. **Every fetch of a live feed counts against its account** (`feed:<id>`), so a leaked address costs one loans query every twelve seconds at most, against a calendar app polling every few minutes at its quickest. A secret that opens nothing is a 404 and counts nowhere, for the validation door's reason: it is 256 bits, and an address key would let a stranger hold every feed behind one reverse proxy shut for as long as they kept fetching |
| `POST /api/patron-validation/check` | 300 / min | caller | The validation door EZproxy asks. Every check spends one bcrypt comparison, so this bounds one caller's work: five a second, at 315 ms a comparison (cost 12, measured on 2026-12-01) about 1.6 cores. **Keyed on the caller, never the address**, so two EZproxy servers behind one address never share a window. Guessing is bounded per patron by the door's own rest (*EZproxy may ask whether a patron is valid*), not here. A secret that is no caller's is a 401 and counts nowhere: it is 256 bits, and an address key would let a stranger close the door for every caller behind one reverse proxy |
| `POST /api/patron-validation/check`, per source | 20 / min | caller + patron's address | The `ip` a proxy sends, an IPv6 address by its /64. **Asked before the caller's row**, so one source refused spends none of the caller's window and a stranger typing at the proxy's login page shuts out only themselves. Twenty leaves a patron mistyping room. A proxy that sends no `ip` has the caller's row alone |
| SIP2 connections that end without a login | 10 / min | address, an IPv6 address by its /64 | The SIP2 listener's login window (`backend/sip2_listener.py`): one source spending handshakes and secret lookups, closed before its next handshake once spent. **Its own key table, not sign in's**: every source that connects adds a key before any handshake, and in a shared table enough of them would fill it and refuse every member's sign in. |
| `GET /api/books/export` | 5 / min | username | **The import row's reason, not a new one**: the cost lands on this deployment's own resources rather than on a credential, a supplier or a stranger, which is the cost the `/api/imports/*` row above states and measures. One call walks the whole of one member's visible shelf, `marc.EXPORT_PAGE_RECORDS` rows at a time, holding a worker thread and a database session for the life of the response. Five a minute because a member comparing every format the menu offers spends one start on each, and five leaves at least one retry over that; `tests/test_ratelimit.py::TestTheExportDoorIsRationed` fails when a new format leaves none. **It counts starts, not responses in flight**, so five concurrent walks by one member are inside it and nothing counts across members at all; bounding that is a concurrency limit, which this is not. Keyed on the authenticated username rather than the address, because behind a reverse proxy an address collapses a household into one bucket and the retry hint is computed from that bucket's first hit, so a shared bucket would tell one member when another last exported |
| `GET /api/backup` | 3 / min | username | The same reason and a different unit, which is why it is a second counter rather than a share of the one above: this builds the whole database and every cover image in one pass and holds the result in memory before a byte is sent. Sharing a budget would let a member's exports ration the administrator's backup. Three a minute is the impatient second click plus one. **It bounds how often an archive is built and neither how large one is nor how many are built at once**: the archive byte ceiling is the restore upload's cap and is not read on the way out, so the download is capped by nothing |
| `POST /api/labels/plan` | 90 / min | username | The export row's reason, on a counter apart from the PDF door's: the print dialog asks for a plan each time a member changes the stock, the scheme or the start position, and on one shared counter those asks spent the ration the print needed. The plan lays out at most 500 copies and draws nothing, measured at a quarter to a half of a PDF request, so ninety a minute is about the CPU the PDF door's thirty allows |
| `POST /api/labels/pdf`, `POST /api/labels/calibration` | 30 / min | username | The export row's reason: the same layout plus every label drawn into bytes held in memory. A member prints once per job, so thirty is a loop. A calibration page draws one sheet of outlines, at most 1000, and is the same kind of work, so it spends the same counter |
| `POST /api/settings/catalogue-sources/{source}/test` | 10 / min | the deployment | An admin's **test this source** sends one lookup to a catalogue on demand, so the cost lands on somebody else's server, the metadata row's reason. **Keyed on the deployment rather than the admin**, because two admins pressing in turn are still one server asking. Admin only as well, since unbounded the button is a request generator with a friendly label |
| `GET /api/books/{id}/headings/suggest` | 120 / min | username | **The import row's reason again**: each ask reads the local vocabulary copy and nothing outside it, so the cost is this deployment's own, a prefix scan holding the single SQLite connection. Two a second covers a cataloguer typing against the field's 300 ms pause; what it stops is a script asking in a loop |

The last three of the first six are the ones that are not about this deployment: spending somebody else's
quota is a way to get this deployment's address rate-limited upstream, which loses
metadata for everyone. Sixty a minute is far above scanning a shelf by hand.

Everything else needs a valid token, so the thing worth bounding is guesses at getting
one. The public catalogue is the exception to that sentence, which is why it has a
limit of its own: see [The public catalogue](#the-public-catalogue).

`backend/ratelimit.py` is hand-rolled rather than slowapi, and the reason is load-bearing:
**the useful key for a login limit is the username being attempted**, and a
middleware-style limiter cannot see it, because its key function runs before the request
body is parsed. Keying on the source address instead is worse than it looks here, since
the app sits behind a reverse proxy: every request appears to come from the proxy, so the
limit is either effectively global or depends on `X-Forwarded-For`, a header the client
sets and can rotate to evade the limit. A username cannot be rotated: it *is* the thing
being attacked.

A successful login clears the count, so someone who mistypes twice and then gets it right
is not left rationed.

Storage is in-process, which suits a single container with a single worker. Restarting
clears the windows, an accepted tradeoff for not adding Redis to a catalogue this size.

## Uploads

`backend/uploads.py` decides the format from the file's **leading bytes**, never its name.
A filename is caller-controlled, so the previous extension check decided nothing: anything
at all could be stored as `12.png` and then served back from this app's own origin.

- Accepted: JPEG, PNG, WebP. JPEG is stored as `.jpg` so a book has one predictable cover
  filename.
- **SVG is refused.** It can carry script, and these files are served from our origin.
- 5 MB cap. The body is read into memory before it is written, so an unbounded upload is a
  denial-of-service, not just an untidy file.
- A RIFF container that is not WebP (a WAV, say) is refused rather than accepted on the
  strength of its first four bytes.

### The welcome screen's images are encoded again, and public only in library mode

A welcome screen image is shown to anybody standing at a Lectern, so what an admin's phone
put in the file must not reach them. After the sniff and the cap above,
`uploads.normalise_image` decodes the bytes and stores only the server's own WebP encoding
of the pixels:

- **Nothing but pixels survives**: no EXIF, so no GPS and no camera serial, no ICC profile,
  no XMP, no comment, and no trailer after the image. The EXIF orientation is applied to
  the pixels first.
- **Only the JPEG, PNG and WebP plugins open the file**, whatever the bytes claim. Its EXIF
  block is still parsed, by Pillow's TIFF directory reader, to apply the orientation; a
  block it cannot read leaves the pixels as they are.
- **A header claiming more than `NORMALISED_PIXELS_MAX` pixels is refused before a pixel is
  decoded**, so a small file declaring a vast image costs nothing, and the longest stored
  edge is `NORMALISED_EDGE_MAX`.
- **One image is decoded at a time in the process, and at most one per request.** An upload
  arriving while the screen holds five is 409 before its bytes are decoded. Nothing bounds how many uploads an admin makes
  in a row, so the bound is on memory at once, not on the total decoding work.

The image routes are admin only. The two reads a Lectern makes, `GET /api/welcome` and
`GET /covers/welcome_<token>.webp`, need no session and answer 404 outside library mode,
like the library's name and hours. The file route serves a token only while the screen
lists it, so a removed image stops being served with the write that removed it. A token is
random and spent once, which is why the file may be cached as immutable. It is cached as
`private`, so a shared cache in front of the server keeps no copy to serve after a
removal; a browser that already holds one keeps it for up to a day.

### The two catalogue uploads, which are not images

`POST /api/imports/csv` and `POST /api/imports/marc` take a file that is parsed
rather than stored, so magic bytes decide nothing and the bounds are different
ones. Both go through `_read_upload`, so both are capped at `MAX_UPLOAD_BYTES`
and both spend one of `/api/imports/*`'s three a minute.

**MARC adds two refusals a byte cap cannot make, and both are about a parser
whose cost is not the body's size.**

* **A doctype anywhere in the file.** `xml.etree` expands internal entities, so
  a body carrying one can define an entity worth a thousand times its own bytes:
  measured on this project's Python, ten characters nested six deep expand to a
  million. This is `metadata._parsed`'s refusal applied where the surface is
  larger, since an upload is chosen by the caller and a catalogue response is
  not.
* **A NUL byte in the first kilobyte**, which is a UTF-16 or UTF-32 file. The
  doctype check is a byte scan, so it is exact for the ASCII compatible
  encodings and blind to the rest; refusing the rest is what makes the scan a
  guarantee rather than a guess. Measured over every encoding pyexpat's
  unknown-encoding handler accepts: all of them are ASCII compatible and none
  maps a byte above 0x7F onto a character of `<!DOCTYPE`, and the two codecs
  that would, `mac_arabic` and `mac_farsi`, expat refuses by name.
  `tests/test_marc.py` carries the evasion this exists for: the same entity
  bomb, encoded UTF-16 so that `<!DOCTYPE` is not a byte substring of it,
  **referencing the entity from a real `245 $a`** and asserting the refusal by
  message. An empty `<collection/>` with a bare `pytest.raises` would pass
  with the guard deleted, because the reader then falls through to "no MARC
  records".

**A record count cap on top of the byte cap**, 20,000, refused rather than
truncated. Both bounds are needed and neither substitutes for the other: minimal
MARCXML records are small, so a body well inside the cap can still be tens of
thousands of records, each of which costs a parse, a match against an in memory
index and possibly an insert.

**Nothing caps the MARCXML export, and what bounds it is the peak rather than the size.**
A shelf of any size is exported in full: there is no cataloguer to split it and a short
file is a silence. What is bounded is the server, which walks the shelf
`marc.EXPORT_PAGE_RECORDS` rows at a time and writes one page of XML at a time, so one
authenticated `GET /api/books/export?format=marcxml` costs a page of each rather than the
whole catalogue in memory. Measured through the route with descriptions of 200 characters,
`tracemalloc` peak above the baseline: 55.05 MiB against 1.02 at 10,000 books and 219.06
against 1.05 at 40,000, where the first rises with the shelf and the second does not. The
download and the wall clock are not bounded, and neither is the number of concurrent
exports. **The CSV, txt and HTML arms of the same route walk the same pages**, and they had
to: none is gated by library mode, so any authenticated member reaches them, and the CSV
arm carries the description column as well.

**So the concurrency hazard is not behind a feature flag any more.** It is stated here
rather than pointed at: nothing else in this document covers it. Each export holds its
pooled connection for the whole download, and `database.py` passes no pool arguments, so
the limit is the library default of five plus ten overflow: fifteen concurrent exports
exhaust it. **That number did not move with the paging**: a
streamed body held the connection under the old shape too. What moved is who can reach the
shape, from a deployment with library mode on to every authenticated account.

**What a mid walk failure leaves is a truncated file rather than an error.** The status
line goes out before the first page, so a failure at page k answers 200 and stops. For
MARCXML the artefact self invalidates, because an unclosed `<collection>` is refused by
every parser. **A short CSV is a valid CSV**, and it is the file `POST /api/imports/csv`
reads back, so the same failure loses member data quietly on the backup path. A short HTML
page renders too, because a browser closes an unclosed `<tbody>` without complaint; nothing
reads that page back, so it loses no data. It needs no
privilege to induce: the work is spread across the download now, so a write holding the
lock for longer than the five second `busy_timeout` raises under the walk instead of
before it, and `database.py` names an import, a restore and emptying the trash as the
writes that are not short. The chunked terminator is the
signal that is left, and a buffering reverse proxy sits in front of many deployments;
whether one erases or restores that signal here is unmeasured.

**The writer drops what XML 1.0 cannot carry.** `ElementTree` serialises a
control character verbatim, so one `\x0c` in a member typed description would
produce an export no parser will read, this app's own included. Nothing upstream
refuses them: a description is `Text` with no character class, and a catalogue's
`520` is whatever that catalogue sent. This is an availability guard on the
export rather than an injection one; MARCXML has no executable construct and
`ElementTree` escapes the rest.

**A declared multi-byte encoding is a 400, not a 500.**
`ElementTree.fromstring` raises `ValueError` rather than `ParseError` for an XML
declaration naming `EUC-JP`, `Shift_JIS`, `gb2312`, `big5` or `UTF-7`, and a
handler catching only the second answered a 92 byte body with a traceback. Both
are caught.

**A MARC record is held to the bounds `POST /api/books` applies.** It was not,
and the cost was measured rather than imagined: one 3.7 MB upload of a single
record stored a 3,000,000 character title into a `String(500)` column and made
`GET /api/books` answer with 3.8 MB. SQLite does not enforce a `VARCHAR` length,
so nothing failed; on an engine that does, the flush aborts the whole transfer.
The sharper one is `series_index`, which the API bounds at 1000: a ten character
`245 $n` stored `1e9`, and `GET /api/books/series` computes
`set(range(1, max(held) + 1))`, which at a measured 70.5 bytes and 0.624 seconds
per million elements is roughly 70 GB and ten minutes, again on every request
until the row is found. `catalogue.Record` holds every incoming scalar to
`catalogue._TEXT_CEILINGS` and `_NUMBER_RANGES`, which are imported from the
declarations they mirror, `models` for the text ceilings and the request body's
own `Ge` and `Le` for the numeric ranges, so a field added later inherits the
bound once it is named in one of those two tables, and
`tests/test_marc.py::TestEveryColumnTheImporterWritesIsBounded` is what requires
it to be. `importing.within_bounds` is the belt behind that, and applies nothing
the tables have not already applied.

**The MARC preview publishes no ISBN existence oracle.** Every count in
`MarcPreviewOut` reads only Books the caller can see: a record whose ISBN only a
Book they cannot see holds is created as their own Book, as the add door does
(owner, Q222), so the preview counts it with the records nothing holds. A
preview writes nothing, so a count of hidden holders there would be a cheap probe
of which ISBNs this house holds; with no such count there is nothing to probe.
`ImportResultOut.skipped` counts titleless records only, for the same reason.

**Library mode gates both**, on the server, at 403. See
[api.md](api.md#marc21-in-and-out).

## Downloaded covers

A cover resolved from an image service is **fetched by the server and stored here**, and
`cover_url` becomes `/covers/<id>.<ext>`. That is a privacy change as much as a reliability
one.

**What it stops.** A hotlinked cover made every reader's browser request an image from
`covers.openlibrary.org`, `portal.dnb.de` or Google, once per book, on every render of the
grid. Those requests carry the reader's address, and the URL carries the ISBN, so the image
service learned which books the library holds and roughly when they were being looked at.
Measured on the running deployment before the storage outage, the covers directory held zero
files, so this described every cover in the library.

The bytes are untrusted input from a third party, and are treated as such:

- The extension comes from the **magic bytes**, through the same `uploads.sniff_image_extension`
  an upload goes through. Never from the URL, which has no extension in the DNB's case anyway.
- Capped at `MAX_UPLOAD_BYTES` and read in chunks, so a service answering with an endless body
  is refused at the cap rather than filling the container's memory.
- Written through `cover_store.write` and tied to the row's commit by `cover_store.settle`,
  so a failure mid-write cannot leave a book pointing at a file that is no longer there, and
  the other formats of the same book go only once the row naming the new file commits.
- Served by the authenticated cover route, which applies `visible_to()`. Storing covers does
  not widen who can see one.
- Deleted when a book is purged and when a merge discards the loser's, because a cover file
  outliving its row is not only clutter. On SQLite a deleted book's id is never issued again
  since revision 0850786d1753. One freed before it and above every surviving id, trashed rows
  included, can still go to the next book once, and a database downgraded below it gives an
  insert `max(rowid) + 1` again, which reissues a freed id above every survivor. That book
  would inherit somebody else's cover.

`COVER_HOSTS` and the CSP's `img-src` are unchanged: a failed download keeps the remote URL,
so the policy still has to permit it.

### The server fetches a URL a member chose, so the host is checked

`cover_url` arrives on `BookCreate` from any signed-in member, and registration is open by
default. Adding a book makes the server fetch it. Without a host test that is an
authenticated caller choosing which address the pod connects to, being redirected into
private space and down to plain http, and reading an image-shaped answer back out.

`covers.is_fetchable` is the gate, derived from `COVER_HOSTS`, applied in **both**
`covers.download` and `covers._check` before every request. `follow_redirects=False` on the
client both share: redirects are walked by hand with a limit of two hops and `is_fetchable`
re-run on each `Location`, because a client that follows them turns one allowed host into a
way to reach any other. A `Location` whose host cannot be decoded is refused with the rest,
which it was not: httpx builds the redirect request even with redirects off, so an
undecodable host raised a `UnicodeError` past a handler that catches `httpx.HTTPError` and
out of `covers.resolve` into the metadata lookup that calls it. **The same refusal covers
the first hop**, which is not a redirect at all: `is_fetchable` admits
`https://xn--a.googleusercontent.com/x.jpg` through the `*.googleusercontent.com` wildcard
and `httpx.URL()` raises on it before any transport runs, so a member's own `cover_url`
reaches it. Refused with it: any scheme but https, any host not on the list, a non-default
port, and a URL carrying credentials (`https://covers.openlibrary.org@evil.test/` reads
as a listed host to a person and resolves to `evil.test` in every client).

**The blind version of this needs no stored cover.** `covers.resolve` puts a supplied URL at
the front of its candidate list and calls `_check` on it, and `_check` streams a GET. Storing
the bytes is what turns a blind request into a read. Both call sites are checked; checking
only the download would leave the blind request open and look closed.

`is_fetchable` is deliberately **not** `storable`. `storable` governs what a browser may be
pointed at and must keep admitting any `https://` URL, because a hotlinked cover is the
fallback when a download fails. What may be rendered and what this server may connect to are
different questions with different answers.

**The host rule says nothing about where that host answers, and the address policy is the
second half.** `covers._client` builds the cover walk's client with
`fetch.pinned_client(fetch.PUBLIC_ADDRESSES)`, which resolves the name once per request,
refuses every class of address but public, and connects to the literal that passed, so a
listed host whose resolver answers inside this cluster is not fetched. It is defence in depth
rather than the primary control here, and stating which is which matters. The member picks
the URL and `is_fetchable` is what refuses it; this refuses an address behind a host that
rule already admitted, which is the residual a fixed allowlist still leaves: two of the six
entries are wildcards, and DNS for any of them is answered by somebody else. `opds.py` takes
the same policy under `HOUSEHOLD_ADDRESSES`, which admits private space because a
household's own server is there; no image service is, so this door admits none.

**One hop is bounded by wall clock, not by a read timeout.** A per read timeout bounds a
read, so a service sending chunks just inside it holds the socket for as many reads as it
cares to make. Measured, a 1.0 second budget bought 1.973s of `covers.download` and 7.900s
of `covers._check`. Each hop runs inside an `asyncio.timeout` of `min(TIMEOUT_SECONDS,
what is left)`, so the interactive budget is the ceiling it claims to be and a walk with no
budget is bounded per hop rather than not at all.

`POST /api/books/covers/backfill` is scoped to the books the caller can see. It is not
admin-only, because `visible_to()` has no admin bypass and an admin-only backfill could
therefore never repair another member's private books. It is rate limited instead.

### Only an image reaches the covers directory

The cover route reads a file's `Content-Type` off its **filename** and never off
the file (`routers/covers.py:_MEDIA_TYPES`, indexed by the stored file's extension). What makes
that safe is the extension allowlist rather than the accuracy of the name: every type it
can produce is a raster format a browser decodes and cannot execute, and `image/svg+xml`
is absent from both the allowlist and the served types, because an SVG is a document with
script in it running under this app's own origin.

So the property that has to hold is that every byte in that directory is one of those
formats, and it is a property of **one module**: `cover_store` is the only writer, it
sniffs everything arriving from outside the directory, and
`tests/test_cover_store.py::TestTheDirectoryHasOneOwner` fails the build if a second module
addresses the directory or reaches a writer under it.

No caller composes a filename or chooses between writers. Four paths bring a cover in,
and each brings bytes rather than a decision:

| path in | what it brings |
|---|---|
| the cover upload, the login background and a welcome screen image | bytes, size capped, refused as a 400 if not an image; a welcome image is encoded again first |
| a cover downloaded from an image service | bytes, capped and refused if the body is not an image |
| a merge carrying a losing instance's cover, or a further image made the shelf cover (`cover_store.cover_bytes`, `cover_store.image_slot_bytes`) | bytes already in that directory |
| a restore (`backup._cover_bytes`) | bytes read from the archive, header sniffed while streaming |

**Restore reads the bytes too.** Trusting the archive entry's suffix would let an archive put
anything at all under a cover name. An entry whose bytes are not an image this app serves is
skipped, named in a warning, and left out of the restored count.

**Skipped rather than refused**, and every failure of the write is skipped the same way,
because the cover loop runs after the database is committed: raising there would answer 500
on a library whose rows are restored and whose covers are gone, which is neither the backup
nor what was there before. A skipped cover shows the placeholder and its row is intact.

**Three bounds, stated rather than left to be assumed.**

The sniff is the magic bytes and nothing more. It is not a decoder, and it is deliberately
the same test an upload gets: a restore stricter than the upload path is one that fails on
this app's own backup, which would cost a library its covers to buy nothing. A valid header
followed by rubbish passes here exactly as it passes an upload.

It asks whether the bytes are an image, **not whether they are the image the name claims**.
Requiring the two to agree would delete a working cover: an `<img>` decodes by magic
number, so a legacy `1.jpg` holding PNG bytes displays today, and the label the route reads
off the filename is not what makes it appear. Correcting such a name means renaming the
file and repairing the row that points at it, which is its own change.

And the sniff is **not** what stops a stored file executing in a browser. Three mechanisms
do, for three different loads, and it is worth separating them because each has a different
reason to stay.

A browser sniffs raster formats in an `<img>` and never sniffs its way *into* SVG, so what
gates the scriptable case there is the declared type, and behind it the extension allowlist,
which admits no scriptable type at all. That is why a mislabelled JPEG and PNG are
interchangeable in an image tag and an SVG is not.

For somebody who navigates straight to the URL it is `X-Content-Type-Options: nosniff`, which
`middleware.py` sets on every response: measured, HTML stored as `1.jpg` is served
`content-type: image/jpeg` with `nosniff`, so a browser will not render it as a document.

**And `nosniff` has a sharper job here than the navigation case**, which is the one that
would be missed if somebody ever weighed removing it from this route. The policy is
`script-src 'self'` and `style-src 'self' 'unsafe-inline'`, so a cover URL is a same-origin
URL that a `<script src>` or a `<link rel=stylesheet>` is permitted to load. The sniff above
accepts a valid header followed by arbitrary bytes, and a stylesheet parser skips leading
garbage, so `nosniff` plus the `image/*` type is the only thing refusing those two loads.
`frame-ancestors 'none'` on the cover response refuses framing from anywhere, and
`object-src 'none'` on this app's own pages stops an injection here from embedding one; a
third party page is not bound by our `object-src`, and what makes a cover inert there is
the image type plus `nosniff`.

A crafted archive naming a path outside the directory is a separate and older question:
`backup._safe_cover_name` takes the final component only and refuses anything carrying a
separator, so nothing is written outside the covers directory whatever the entry is called.

## Catalogue requests

The catalogue sources are asked for records: Open Library, the DNB, K10plus, the
BnF, the Library of Congress, the Austrian National Library, the Spanish National Library,
the National Library of Greece, the Czech National Library, the Polish National Library,
LIBRIS, the Swedish union catalogue, the Royal Danish Library, BIBSYS, the Norwegian union catalogue, Melinda, the Finnish union catalogue, the Biblioteca Nacional Argentina, the Biblioteca Nacional de Uruguay and Google Books over HTTP, and the SBN, Italy's union catalogue, PORBASE, Portugal's, the National Széchényi Library, Hungary's national library, and the Slovak National Library over Z39.50. `backend/fetch.py` is the only place an HTTP
client for them is built, and `backend/tests/test_fetch.py` enforces that with an AST pass
over the tree, because the defect that produced the module was ten hand built clients that
agreed on the timeout and agreed on nothing else.

**There is a second transport, and four seeded sources use it.** `backend/z3950.py` speaks
Z39.50 to national library catalogues, which is the only protocol several of them offer. A
row whose transport is Z39.50 reaches it through the same dispatch as every other source,
and `targets.Target` refuses such a row if it names a credential, because this door carries
none and a login would be dropped rather than sent. It carries the
same bounds by construction rather than by resemblance: `MAX_RESPONSE_BYTES` is the same
2 MiB, counted on the records as the client renders them rather than on chunks; the record count is bounded because
the protocol answers a search with a hit count and hands over records only for the
positions asked for; and one absolute deadline covers the open, every search and every
record on an association. **The client parses what a target sends, in process**: libyaz, a
C library, decodes each record and converts its character set to MARCXML before anything in
Python reads it, so a hostile record meets C code first, and no image scanner enumerates
that library (`docs/architecture.md` says why). A record it cannot render is dropped and logged rather than read, and a record in
another format than the one asked for is dropped too. It has no host allowlist for a seeded or registry row, for the reason below. A
typed catalogue is the row built from stored configuration, and for it `z3950.pinned` hands
YAZ the literal address the typed door classified, since the protocol carries no `Host` and
these targets no TLS. **Whether YAZ then connects to that literal without resolving again is
unmeasured**, so a typed Z39.50 catalogue is refused until a probe in a pod measures it:
[Typed catalogues](#typed-catalogues).

**There is no host allowlist for a shipped catalogue, and that is the difference from a
cover.** A cover URL is member input, so `covers.is_fetchable` has to decide whether this
server may connect at all, per redirect hop. A seeded or registry catalogue URL is a module
constant plus a query string, so an attacker cannot choose the host and there is nothing an
allowlist would refuse. A typed catalogue's host is chosen by an admin, so it is bounded by
address class instead: [Typed catalogues](#typed-catalogues). Merging the two would
mean adding every catalogue host to `COVER_HOSTS`, which is what the CSP's `img-src` is
generated from: the browser policy would be widened to pay for a fetch policy.

### An address a person typed is resolved once and connected to at that address

**The argument above holds for a module constant and for nothing else**, and four doors'
addresses are typed by an admin: the household OPDS server, the OAI-PMH repository the
harvester reads, a typed catalogue, and the webhook URL, whose own section is above. The
typed catalogue door has a section of its own below. `fetch.pinned_client` is
what the first two go through; the webhook is not wired to it, and that section says why the
decision is open rather than made.

**What the OPDS and harvester doors' client does.** `fetch.pinned_client` resolves the name, classifies
**every** address the resolver answered with, refuses the ones its policy does not admit, and
then makes the request to the literal address that passed, carrying the name in the `Host`
header and as the TLS server name. That last step is the one that matters: a check on its own
is walked past by a second lookup answering differently, which is DNS rebinding, and there is
no second lookup here. Each
request in a walk resolves and classifies again, so a name that changes its answer between
one page and the next is refused on the page where it changed.

**Which addresses are refused is the door's decision, not the mechanism's.**
`fetch.HOUSEHOLD_ADDRESSES` admits loopback, RFC 1918 and public addresses, because a
household's own library server is on the household's own network. It refuses link local,
which is never a household server and is where the cloud metadata endpoint sits, along with
multicast, the unspecified address and every range nobody enumerated.
`fetch.PUBLIC_ADDRESSES` admits public addresses only, which is strictly less than the
household policy admits, and `covers._client` is its caller: every image service on
`COVER_HOSTS` is on the internet. `fetch.Door.TYPED` uses `fetch.TYPED_ADDRESSES`, the same classes with every answer required to pass.

**What this is not.** Under the household policy this is not a request forgery control: an
admin's address still reaches this pod's own loopback, every ClusterIP and the router, and
so does a name that resolves to any of them. **One range changed.** What limits the rest is
unchanged and is in Known limits below. A name at a public address that proxies inward is
refused by nothing here, and no address policy anywhere can see it.

**Three of the seven outbound doors are not wired to it**, and the count is worth reading
against the list rather than past it. The seeded catalogues are not, because their hosts are
module constants. The webhook is not, because which policy fits it is undecided rather than
known. Z39.50 to a shipped host is not, because pinning is done by rewriting an HTTP request
and it speaks none; a typed Z39.50 host would be pinned by its literal address, and is
refused until that is measured.

**Redirects are walked here, and only to the same host.** Measured live with redirects off,
Open Library is the only source that redirects at all, once, and to its own host. So
following a redirect **off** host was never something a source needed, and it was the whole
of the exposure: a compromised catalogue, or one substituted on the wire, could otherwise
send this server to a host of its choosing. `fetch.get` therefore sets
`follow_redirects=False` and walks hops itself, matching scheme, host and port with the
implicit 443 and 80 filled in, at most `MAX_REDIRECTS` of them. Anything else raises
`RedirectedOffHost`.

That matters most at the nine catalogues with no TLS endpoint, where an on path attacker
could answer for the catalogue: over HTTP the Library of Congress, the National Library of
Greece, the Czech national library, the Biblioteca Nacional Argentina and the Biblioteca
Nacional de Uruguay, and over Z39.50, which has no redirect to follow and no TLS form here,
the SBN, PORBASE, the OSZK and the SNK:
`docs/decisions.md`, "The Library of Congress is fetched over plaintext HTTP, knowingly"
and "The National Library of Greece is plaintext too, and the identity check is what that
costs". Substituting a record is still open to such an attacker; turning one request into a
request against an arbitrary internal address is not.

**The National Library of Greece answers on two paths and only one of them can check what
comes back.** On an ISBN lookup a record has to name the ISBN that was scanned, because
`marc_fields.Fields.claims_isbn` refuses one that does not, so a substituted record chooses the
metadata for the book in hand rather than the book. On a title search there is no
identifier to check against, so a substituted body can offer any row it likes and a member
picks one from a list. That second path is exactly the Library of Congress's exposure,
which is title search only: the Greek source's search surface is **not** narrower than it,
and its lookup surface is the half that is checked.

**The Library of Congress name authority file is the same exposure on the author side.** It
is asked on the same plaintext gateway, so an author's name crosses the path in the clear as
a title does, and a substituted answer can offer any person under it. What bounds that is the
confirmation: a lookup writes nothing, and the number a member confirms is the one on
the screen, so the attacker's choice reaches the store only through a person picking it.

**Two of those five carry a login, and that is a different exposure rather than more of
the same.** The Argentine and Uruguayan national libraries answer only over plaintext and
only to an authenticated request, so a lookup there puts an HTTP Basic header on an
unencrypted connection. What that credential opens is a public catalogue and nothing else:
each library publishes its pair itself, and this build ships that published pair, so a stock install puts
nothing on the wire its issuer has not already disclosed. **An install that has its own
arrangement with a library is putting a private login on an unencrypted connection**, which
is stated here and beside the field because that install is anticipated rather than
hypothetical: a login an admin enters replaces the shipped one, which is what leaves room
for it, and the exposure is the price of using it here. The header is
computed per hop from the origin the credential was set for, so a redirect cannot carry it
elsewhere even if the hop check were bypassed, and a diagnostic from that target is logged
as its URI alone because the target's own error text quotes the user name back.

**A `Location` naming an unusable host is refused the same way**, and it is worth knowing
why it needed separate handling. httpx builds the redirect request inside `send()` **even
with `follow_redirects=False`**, to populate `response.next_request`, so `idna.decode` runs
on the header value before this module sees the response and the hop check never runs.
`http://xn--a.gov/x` raises `IDNAError`, which is a `UnicodeError` and therefore a
`ValueError` and **not** an `httpx.HTTPError`, so it escaped the handler eight of the
thirteen `try` blocks around a `fetch` call use, and took a whole search down with a 500
instead of dropping one source. It is converted to `RedirectedOffHost` at the boundary.

**A second `ValueError` reached the same gap from inside the parser**, and the cap could not
help with it. `bibliographic.pages_from_extent` matched an unbounded digit run and called
`int()` on it; CPython refuses a conversion over 4,300 digits and raises `ValueError`, so a
single MARC record with 4,301 digits in its `300 $a` turned both `GET /api/books/search` and
`GET /api/books/lookup` into a 500 for **every** MARC source at once. The poisoned envelope
is 4,870 bytes, 0.23% of `MAX_RESPONSE_BYTES`, and more to the point it is **larger than the
smallest honest response that source sends**, whose measured floor is 4,585 bytes over 50 live
lookups. No cap that still admits a real lookup could have refused it, which is what makes
this the clearest case that a transport bound and a parser bound are not substitutes. The
digit run is bounded and range checked, and an over-long run is refused rather than having its
tail read as a page count.

**The response body is bounded whichever host answers**, which is the half that does not
depend on trusting anybody. `fetch.MAX_RESPONSE_BYTES` is 2 MiB and **the count is over raw
wire bytes**: compression is never requested, and a `content-encoding` other than `identity`
is refused on the header.

**Counting decoded bytes instead does not work.** `aiter_bytes()` hands the decoder a whole
raw chunk before yielding anything, so the decompressed allocation happens *before* the
running total is compared to the limit. Measured: **65,250 wire bytes reached 67,108,864
counted and 148.3 MB allocated**, and across the six sources `metadata.search` asked
at once when that was measured, 463.8 MB peak in a pod limited to 512Mi, against a cap
advertised at 1 MB. It asks more now, so that figure is the shape it was taken at rather
than today's. Reading `aiter_raw()` under `accept-encoding: identity` brings the same payload to
0.1 MB.

Measured live across eight worst case queries at each source's record ceiling, the largest
honest body was K10plus `pica.all=geschichte deutschland` at 687,481 bytes, so the cap sits
3.05x over it. The NLG, measured later at 604,964 bytes, did not move that.
Parsing retains a measured 15.28x the wire bytes, giving a worst case of about 256 MB
against 512Mi, which a test asserts. That test reads the source count off
`metadata.search` rather than restating it, because a literal count goes on passing when a
source is added. The margin is deliberately generous rather
than tight: the same quantity measured 587,810 bytes three days earlier, so the tail is being
sampled and not bounded.

Going over raises `fetch.ResponseTooLarge`, which is an `httpx.HTTPError`, so it lands in
the handler every caller already has for a timeout: that source is unavailable and the
other seven answer. `metadata._parsed` is the other half of the same bound, refusing a doctype so
that an honest looking body cannot expand past the cap after it has been let through.

**The whole request is bounded in time, not each read.** `TIMEOUT_SECONDS` is a budget for
one call including its redirects and its body, enforced by an `asyncio.timeout` around the
whole walk. A per read timeout bounds nothing useful: measured, a body trickled 20 bytes at a
time under a 1.0 second read timeout completed in **18.0 seconds**, and at the shipped
settings that is roughly 109 days of held request. The same trickle now raises
`DeadlineExceeded` at 1.001 seconds.

### Typed catalogues

An admin may add a catalogue this build does not ship by typing its address, when
`ALLOW_TYPED_CATALOGUES=true` and library mode is on (`docs/configuration.md`). Off by default:
off, its routes answer 404 and no typed catalogue is asked, while the rows stay. **This makes
the server a request generator aimed where an admin points it**, a different capability from
anything else an admin holds, because the pod can reach cluster addresses and a cloud metadata
endpoint. So the host is bounded by address class, since no list of hosts could name one
nobody predicted.

**What the typed door does**, `fetch.Door.TYPED`, on every request:

| Bound | What it refuses |
|---|---|
| `fetch.TYPED_ADDRESSES`: every answer must be public, then a pin to a literal that passed | a name with any answer that is not public, so a public answer beside a private one admits nothing; loopback, RFC 1918, link local with `169.254.169.254`, an IPv4 mapped IPv6 form of any of those, and a second lookup answering differently, which is DNS rebinding |
| `follows=False` | any redirect, raised as `RedirectRefused` after one request |
| `fetch.typed_port` (owner, Q216) | every privileged port but 80, 443 and 210, so a request cannot become a foothold in mail or another protocol |
| `trust_env=False` | a proxy named in the environment, which would otherwise choose where the request goes |

**What the address may hold is checked as text when it is added** (`fetch.typed_address`):
http or https, no user name or password (`https://catalogue.dnb.de@evil.test/sru` reaches
`evil.test`), no query or fragment, ASCII only, and one host as two parsers read it. The name is
then resolved once and refused unless every answer is public, so an admin learns at the form rather
than at the first scan.

**What a typed catalogue may not carry**, refused by `targets.Target` and again by
`ck_catalogue_targets_typed` for a row that arrives by restore: a credential of any kind,
metering, a title search, a bespoke adapter, author identifiers, or a waived identity check. It
answers ISBN lookups only, after every other catalogue missed, within a timeout of its own, so
a record it returns must name the ISBN that was scanned.

**A restored typed catalogue arrives switched off** (owner, Q218), because a restore writes
rows past every check above. Switching one on reruns them, and the history records the
restore and which rows it switched off. The switch and the history commit with the restore,
so a restore that fails leaves either the library it replaced or every typed row off.

**A typed Z39.50 catalogue is refused** until a probe in a pod measures that YAZ connects to
the literal address it is handed without resolving again (owner, Q217).

**What this is not.** A public host that forwards requests inward is refused by nothing here,
and what a typed host returns is parsed by a reader the admin chose, so the right host and the
wrong reader still parse. **An egress network policy on the pod is the outer bound**, and a
deployment that turns this on should have one. **The deployment's own public addresses are
public too**: a typed name resolving to the node's public address, or to the load balancer in
front of the cluster's ingress, is admitted on 80, 443 or any port from 1024 up, which reaches
the kubelet, a NodePort, and an ingress route that trusts the cluster's own egress address. The
egress policy has to deny those addresses by name, since nothing here knows them.

### A catalogue credential is somebody else's login, so it is sealed at rest

Every other secret this application stores is **its own**: an API key it uses, a mail
password for its own mailbox, a webhook secret it signs with. A catalogue credential is
**an institution's account with a third party**, held here on its behalf, and the failure
mode is leaking somebody else's login rather than losing one of ours. That is why it has a
table of its own rather than a row in `settings`. Both are sealed with the same key; the
kinds differ in who owns the secret and what the envelope is bound to.

**Three kinds of secret, and they are not interchangeable.**

| Kind | Owner | Where | Who may replace it | If that person goes |
|---|---|---|---|---|
| The app's own | the deployment | `settings`, sealed | any admin | nothing happens |
| A catalogue account | the library | `catalogue_credentials`, sealed | any admin | nothing happens |
| A member's own login elsewhere | one member | `member_logins`, sealed | that member | deleted with them |

The third is **not** a nullable column on the second's table: ownership changes the
deletion rule, the visibility rule and the read path, and one table answering two
access-control questions is how the answer to one gets applied to the other. Its rows
cascade from the member's own, and its envelope is sealed with the same key under
associated data naming its own kind, the service and the member, so it opens on no other
member's row and in no other table. *A Readwise token leaves only for Readwise* says what
the one such login today is used for.
The distinction is enforced rather than described. Every sealed value is bound to
additional authenticated data naming its kind and its subject, and a login also the origin it
may be sent to (`endpaper/v2/catalogue-credential/<source>/<origin>`; one of the app's own
secrets is `endpaper/v2/app-setting/<name>`, with no origin because it is not sent to one
address), so a ciphertext moved between rows,
between kinds, between subjects, or beside an address a hand-edited archive wrote, fails
authentication instead of decrypting into somebody else's request. **An envelope written under
the previous version is recognised and never opened**, so a login stored before the origin was
bound and not opened since must be entered again.

**AES-256-GCM, one key, and the key is never in the database.** The archive therefore
carries ciphertext that is useless without something the archive does not contain, which is
what makes credentials an admin can add at runtime affordable rather than reckless. Note
what that does *not* claim: on a single machine the key file and the database sit on the
same disk, so this defends the archive and a stolen database file, not somebody holding the
whole volume.

**Every ciphertext records which key generation wrote it.** Four bytes derived from the key,
written outside the ciphertext where it can be read without one and inside the
authenticated data where it cannot be rewritten. Without it a restore under a rotated key
fails identically to a corrupted row, and an admin is left unable to tell "type it again"
from "this is damaged".

**The key is a 24 word recovery phrase, and that is its only form.** BIP-39 English, 256
bits of entropy and an 8 bit checksum, in the environment variable, in the keychain, in the
file and on the screen alike. One representation, because two encodings of one key are two
things that can disagree silently. The checksum is the point: a mistyped or misread word
fails at input rather than producing a different key, which is the same silent wrongness
the generation tag exists to prevent. No refusal ever names a word, only a position, since
the phrase **is** the key.

**A key comes from one of three places**, in this order: `CREDENTIAL_ENCRYPTION_KEY`, this
machine's keychain, or a key file (`CREDENTIAL_ENCRYPTION_KEY_FILE`, else
`credential-key` under the data directory, narrowed to 0600 with `fchmod` on the descriptor
**before** the phrase is written, and opened `O_NOFOLLOW`). The mode is not left to
`O_CREAT`, which applies one only when it creates: a file that already existed at 0644 held
the phrase at 0644 for the length of the write. Two places holding the *same* key is
ordinary; two holding *different* keys is refused, loudly, because whichever won the other's
owner would watch their credentials stop opening and be told nothing. A key in a place this
app cannot write to is refused rather than skipped when it is asked to discard one, since
skipping it reported a key as discarded while it stayed in force.

**An install with no key starts.** Credentials cannot be stored, any already stored are
reported as held and unopenable, and a shipped default is unaffected, because it is a
constant in the build rather than something sealed. **No default key is shipped**, in
any artefact, and that rule is untouched by the shipped login below: a shipped login is a
value its own issuer published, and a shipped key would open every login a deployment
sealed for itself. Creating one is a deliberate act on the settings screen, and it is the one
route in this application whose response body carries a secret: it returns the phrase and
refuses when a key already exists, so "shown once" is a property of the server rather than a
promise the browser makes.

**A lost or rotated key makes every stored credential unreadable, and they must be entered
again. That cost is new**, and saying so is part of the design: the arrangement this
replaced held no catalogue credential at all, so there was nothing a lost key could destroy.

**A login stored before the origin was bound must be entered again.** Such an envelope is bound
to its source and not to its address, so opening it is safe only where nobody can choose the
address it would be opened beside. That held while every catalogue address was a constant in
the code, and it ends once an admin can fork a catalogue or add one, so this build refuses the
previous scheme at every address. A login opened once since that upgrade was re-sealed to the
current scheme then, and is unaffected.

**It is still recognised as an envelope**, so an archive taken before the binding restores rather
than failing over one row, and the row reports itself as needing re-entry.

The recovery phrase mitigates the cost rather than removing it. Said beside the field on the
settings screen, not only here. On a machine nobody
administers this is also the restore story: a backup carries the sealed rows and never the
key, so restoring onto a new machine needs the phrase. That is why there is one.

**Two catalogues' logins ship with the build, and each is the bottom of a ladder of four.**
The Biblioteca Nacional Argentina and the Biblioteca Nacional de Uruguay each publish a
username and password on their own page for librarians, with no stated restriction on use,
so carrying those pairs discloses nothing the issuing library has not. Owner's decisions of
2026-09-07 and, for Uruguay, 2026-09-05;
`docs/decisions.md`, "The catalogue that publishes its own login ships with it", keeps the
case against it as well.

**What makes it safe is that it loses to everything else, and that is a requirement rather
than a consequence.** `credentials._resolve` walks `CATALOGUE_CREDENTIAL_<SOURCE>`, then a
login an admin sealed, then the shipped pair, then nothing, and both the settings screen and
the outbound request walk that one function, so a source cannot authenticate as something
other than what an admin is shown. Removing a login an admin entered falls back to the
shipped pair rather than to nothing, and the screen names which of the four is in force.
Two further properties are worth stating because they are what a reader would otherwise
have to check: a level that is in force and broken does not fall through to the level below,
so a pinned variable set to nonsense never silently becomes the shipped account; and a
shipped pair is bound to the address the library published it for, so it is withheld from a
request to any other origin.

**A hosted deployment serving more than one tenant may offer this, and the operator can
then decrypt every credential on the deployment.** The key is on the operator's machine
whichever of the three stores above holds it, and the operator does not decide whether one
exists: creating a key is `require_admin`, so a tenant's own admin can mint one onto the
operator's disk. **There is no switch that gives tenants the feature while the operator
does not hold the key**, and that is a property of holding the key rather than something a
setting could fix: `docs/decisions.md`, "A catalogue credential is per source row, and the
envelope already says so".

**What an operator can do is withhold it entirely, and that is one variable.** With
`CREDENTIAL_ENCRYPTION_KEY` unset and `CREDENTIAL_ENCRYPTION_KEY_FILE` naming a path in a
**directory that does not exist**, no store holds a key and none can be made to: a
process cannot set a variable for its own next start, the published image carries no
keychain, and the file the variable names is the only store left and it is out of reach.
The screen never offers to create a key, and creating one, storing a phrase and storing a
credential all refuse. It withholds the feature rather than making it safe, which is the
honest description of what the lever does.

**A key file can be unwritable and still hold a key, and only the second fact decides
whether credentials work.** A Docker secret and a Kubernetes Secret both arrive as a read
only file, which is what `credentials._from_file` was written for, and a key mounted that
way is in force for every request while the settings screen correctly reports that no key
can be created here. A read only **mode** on the file is the same trap
one step further in: `access` answers writable for a 0400 file when the process is root,
which most containers are. A read only **mount** does hold, because the kernel refuses a
write to a read only filesystem whatever the uid, but that is a property of how the
deployment is assembled rather than one variable, which is why the recipe above names the
directory instead.

The structural fact underneath is the reason that consequence has to be stated rather than
designed away. One deployment holds one Library, and there is no multi tenancy anywhere in this
application: one database, one roster, one `is_admin` flag and one key in one process. So a
credential an admin supplies is exercised by every other member's lookups, and nothing in
the schema could scope it to one group of readers. The environment-only design this replaced
answered the same question by accident, because the operator held the credential and nobody
else could supply one; this design has to answer it on purpose.

**A credential does not cross a mirror between deployments.** A mirror carries a library; a
credential is a login at a server the receiving deployment was never given.

**The credential never leaves the origin it was set for**, and that is a property of the
secret rather than of the transport. `fetch.py` already refuses a redirect that leaves the
host, and it should: a redirect leaking a page is an information leak. But a redirect
carrying an `Authorization` header off host is account theft, so
`credentials.Credential.header_for` recomputes the header per hop from the origin the
credential carries and answers nothing anywhere else. The header is never set on the
client, which is the arrangement neither guard could see. Both halves of the credential are
`repr=False` with `__str__` overridden, so a `logger.exception` cannot print one.

**The key itself is held to the same rule, and it is the stronger case.** The resolved key
is passed down a request as a value, and those 32 bytes are the recovery phrase: they
convert straight back into the words, so one rendering discloses what opens every stored
credential rather than one login. It is `repr=False` for that reason, and a dataclass with
no `__str__` of its own falls back to its repr, so the one flag covers both renderings and
no second override is wanted. Which store a key came from is still reported, because naming
a value's source is not naming the value.

**A login is resolved by the route that is about to ask, never by the module that makes the
request**, because that module reaches no database. The route hands down a mapping of source
to credential, and the module states what it needs of one by taking a protocol rather than
the store's class, so nothing that sends a request can read the store that holds it.

**A source is a closed value, because it travels.** The key section is sent the source of
any login it cannot open so that somebody can remove one, and a client puts that value in a
URL path. `catalogue_credentials` carries no foreign key and a restore inserts through Core,
so an archive decides it, and an archive is a file an admin was handed on the strength of it
carrying only ciphertext. A source of `../../books/5?` turned that removal into a
`DELETE /api/books/5` under the admin's own token. `ck_catalogue_credentials_source` limits
it to lowercase, digits, underscore and hyphen, at most 32; `credentials.is_safe_source` is
the same rule in Python, which is what makes a hostile archive a 400 rather than a 500, and
one test walks both over one battery so the pair cannot drift.

**Nothing about a credential reaches a response body beyond a masked username**, and the
generation tag is deliberately not served either: it is derived from the key, and a boolean
tells an admin everything they can act on without publishing key-derived material to every
admin session. A 422 is part of that surface: `errors.validation_exception_handler` drops
pydantic's `input` from every entry, because it otherwise echoes the rejected value, and the
rejected value on these routes is a password or a recovery phrase.

**A login that is held and cannot be opened is reported as exactly that**, and not as "type
it in again". The remedy differs by cause: a rotated key, an absent key, a locked keychain
and a pinned variable set to something that is not a credential all present as one
unreadable login, and for those four the fix is on the key and recovers every login at
once. So the row says only that it cannot be read, and the diagnosis sits on the key.

**A login sealed before the origin was bound is a fifth cause, and its remedy is the row.** Such
an envelope is refused at every address: the key is intact, no phrase opens it, and the login is
entered again. It reaches a deployment that stored one before the binding and has not used it
since, or that restores an archive taken before then.

**A key can be discarded.** Closing the tab on the phrase leaves a deployment behind a key
protecting nothing, so `DELETE /api/settings/credential-key` clears it and names the logins
it stranded. Making a key is refused while sealed logins exist and no key does, because
ciphertext is proof a key existed and the answer there is the phrase, not a second key.

**What blocks that refusal has to be removable, including under a pinned source.** A stored
login is sealed ciphertext whether or not the environment also supplies one for that
catalogue, so it counts towards the refusal; deleting it touches nothing the pin supplies.
The screen offers the removal beside the name in the key section rather than on the source's
own card, because a client cannot tell a pinned card has a sealed row behind it: the
per-source answer stops at the pin without reading the envelope.

## Response headers

`backend/middleware.py` sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: no-referrer`, a `Permissions-Policy` allowing only the camera (the
barcode scanner needs it), and a CSP.

In the CSP, `script-src` is `'self' 'wasm-unsafe-eval'` with **no** `unsafe-inline` and
**no** `unsafe-eval`. Those two absences are the half that blunts XSS. `'wasm-unsafe-eval'`
permits compiling WebAssembly and nothing else, and it is there for one thing: the Calibre
library import reads a `metadata.db` in the member's own browser, and a browser refuses to
compile WebAssembly under a bare `'self'`. What it newly admits is that a script which has
already achieved execution may compile WebAssembly it assembles itself; it admits no new
source of script, because `'self'` still decides where every byte comes from.

`style-src` does allow `'unsafe-inline'`, and that is deliberate: React applies the login
background through an inline `style` attribute, and inline styles cannot be nonced the way
scripts can.

The whole policy string is pinned by exact equality in
`backend/tests/test_middleware.py`, and a second test there requires the WebAssembly grant
and a `.wasm` import under `frontend/src` to be present or absent together, so the
relaxation cannot outlive the feature it was added for.

HSTS is sent **only** when the request arrived over HTTPS (directly or per
`X-Forwarded-Proto`). Sending it unconditionally on a LAN deployment with no certificate
would lock members out of their own library after one visit.

## CORS

Off by default. The API and the compiled frontend are served from one origin, so no
cross-origin request happens in a normal deployment.

This replaced `allow_origins=["*"]` with `allow_credentials=True`, which let **any site on
the internet** make authenticated calls to the API on a signed-in member's behalf. Set
`CORS_ORIGINS` (comma-separated) only for a genuinely separate frontend host.

## Errors

A crash returns a generic 500 and **never** a traceback: a traceback names internal paths
and can quote request data back to whoever triggered it. The detail is logged instead,
once: the app answers a route that crashes before its response starts itself, so the server
logs no second copy of the traceback. A crash once the response has started, or in the
middleware around the routes, is left to the server, which logs it whole. A validation
failure is logged by its type, where it failed and the frames, and never the value that
failed, which is a member's data.

Error pages are content-negotiated (a browser gets HTML, a `fetch()` call gets
`{"detail": ...}`) and the wording comes from a fixed table, so an internal exception
message cannot be reflected into a page.

## Container

Runs as **uid 1000, non-root**. `pip` and `setuptools` are deleted from the runtime image:
nothing uses them (uv's virtualenv has its own), and a scanner cannot tell a package you
ship from one you run.

For a `readOnlyRootFilesystem` deployment, `/tmp` must stay writable: FastAPI spools an
uploaded cover into a `SpooledTemporaryFile` that rolls over to disk. Nothing else needs a
writable path outside `DATA_DIR`.

## The one cookie

An `<img src>` cannot carry an `Authorization` header, so under `AUTH_MODE=local` every
cover request would arrive anonymous and 401. `endpaper_cover` is what fixes that, and four
properties keep it from being a hole rather than a fix:

| Property | What it buys |
|---|---|
| `scope: covers` in the token | It is **not** the access token. Every route but the cover route refuses it, so a copy that escapes cannot be replayed against the API |
| `Path=/covers` | The browser never sends it to a route that changes anything |
| `HttpOnly` | Script cannot read it |
| `SameSite=Lax` | Another site embedding `/covers/1.jpg` gets a 401, not a picture |

The scope is the one that does not depend on the browser behaving. Path and SameSite
constrain what the browser sends; the scope constrains what the value is worth to anyone
who has it by other means.

`POST /auth/logout` deletes it. Without that it outlived the session, and on a shared
machine the next person's first page load fetched covers as whoever left.

## Sessions and restore

A restore replaces the users table wholesale, so the id a live token names may afterwards
belong to somebody else: the token for user 3 comes back as a different person, with their
books and, if that row is an admin, their powers. Nothing in the token notices, because the
id is still an id and the signature is still ours.

Every token therefore carries an epoch, and a restore rerolls it, ending every pre-restore
session. The epoch is a random value rather than a counter because the settings table is
itself part of the backup: a counter would be restored to an older number, and tokens
stamped with that number would start verifying again.

### An identity change drops the in-memory cache

React Query's client is created once per page load and does not care who is signed in, and
**none** of the ways the identity changes reloads the page:

| How | What happens in the browser |
|---|---|
| Signing out | the two session keys are removed and the app stays put. `localStorage` is **not** cleared, and what survives is deliberate: see `docs/decisions.md`, *`clearSession()` leaves the saved searches and the last location behind, and that is accepted*, which is where that list lives |
| "Switch account" | A router link to `/login`, deliberately reachable while signed in |
| Switching into a test account | A button in Settings, then a router navigation home |
| The proxy names somebody else | Nothing at all happens in this app |

So without help the next member gets the previous one's cached answers back under identical
keys, and at the default `staleTime` nothing refetches for another thirty seconds.

What that leaks is the whole shelf. `visible_to()` is "public or mine", so a cached listing
carries **private** books, and `my_status`, `my_rating` and `active_loan` are computed per
caller; `/api/stats` and `/api/loans` are the same shape.

`useSession` therefore clears the cache in an effect keyed on the **account id**, not at
each of those four places. Three of them have a call site here and the fourth does not:
under proxy auth the identity arrives from the server, and a change in it is not an event
this app takes part in. Keying on the id is what covers the one that cannot be covered by
remembering, and what makes a fifth path free.

Two properties of that effect are load-bearing:

- It fires only between **two known accounts**. `null` means both "nobody" and "not known
  yet", and the identity is itself two cached queries, so clearing produces a null:
  treating that as a change is an app that clears and refetches for as long as it is open.
- `signOut` clears for itself, because a known account becoming nobody is exactly what the
  effect cannot distinguish, and signing out is deliberate enough to say so.

`houseRules.test.ts` holds the surrounding rule: nothing outside `pages/hooks.ts` and
`api/mutator.ts` writes the session at all, so every identity change passes in front of the
effect watching it. `mutator.ts::endSession` reaches the same place on the 401 path by
doing a full navigation instead, which is why it is the exemption.

## Getting back in, and confirming an address

**A household with no mail server has no mailbox to send a link to**, and that is the
ordinary configuration here rather than a corner: `OVERDUE_MAIL_ENABLED` is off by default.
So both recovery flows end in a **one time code** the member types, and neither builds a
link. That is a security decision and not a convenience: the only source for a base URL on
a request is the `Host` header, which the client sets, so an app that builds a mailed link
from it mails an attacker's host into a member's mailbox.

### An admin confirmed reset

A member who cannot sign in posts their username to `POST /auth/reset/request`. That route
is unauthenticated, because there is no other moment: somebody who could sign in would not
need it. Every other rule follows from that.

- **It answers 202 whether or not the account exists.** A route that said otherwise is a
  roster for whoever wants the household's.
- **At most one live request per account**, and it expires. A queue of pending requests is
  a denial of service against the admin's attention, which is the resource this design
  spends.
- **Making a request grants nothing.** It asks a person to act.
- **It is refused outright under `ldap` and `proxy`**, with a message naming the system
  that does hold the password. A reset there would either do nothing or set a credential
  nothing checks.

An admin approves from the settings screen and is shown a code **once**; what is stored is
a bcrypt hash, so no route could serve it again. The admin passes it to the member out of
band, which is the channel a household with no mail server already uses for everything
else. The member spends it on a new password. **No token is issued**: the code is not a
session and never becomes one.

**An admin may approve another admin's request.** What makes that acceptable is the
asymmetry rather than a further rule: the request is still member initiated, so one admin
cannot start a reset against another. **The honest residual is that an admin can post a
member's username themselves and then approve it.** Nothing in a mechanism can prevent
that, because the request deliberately requires nothing only the member has. What is
prevented is doing it quietly:

- redeeming moves `users.sessions_valid_from`, so **every** session on that account ends,
  the member's own included, and their password no longer works;
- the request row is kept with the approver's name and the date, and the member reads it
  back from `GET /api/users/me/security`.

**A deployment with exactly one admin has no in app path**, because the flow is member
initiated by design and nobody can approve that admin's own request. That case belongs to
the operator: `docs/configuration.md` names the command line reset, which is a capability
whoever runs the container already has rather than a new one.

### Confirming an address

Where `accounts_open_to_outsiders` is on, a new local account must confirm the address it
registered with before it may sign in. **An unconfirmed account may do nothing**: the
refusal is at the boundary that issues a session and at the one that accepts a token, which
are the same function, rather than being a third account state threaded through every write
path where one path forgetting it is a silent hole.

That is only tolerable because **an admin can confirm an account instead**, which is the
primary path for an install with no mail server. It is an assertion about a person, so it
is recorded as one: the account carries that an admin confirmed it and which admin.

The switch is its own setting and is derived from nothing. The auth mode is about where
credentials are checked, library mode is about cataloguing, the public catalogue switch is
about readers rather than accounts, and gating on whether registration is open would admit
every account that registered while it was open and never confirmed, the moment an admin
closed signups.

**The first account in a library is never gated**, since there would be no admin to
override it and no mailbox configured yet.

## Known limits

Worth knowing before exposing this beyond a private network:

- **No CSRF protection**, and none needed as built: the access token lives in
  `localStorage` and is attached explicitly, so it is not sent automatically with a
  cross-site request. Moving *it* to a cookie would change that and require CSRF tokens.
  There is one cookie, and it is not that token. See below.
- **A household OPDS server's address is fetched by this server, with no host allowlist.**
  Loopback and private space are admitted deliberately: a household's own library server
  is on the household's own network, so refusing private space would refuse the feature.
  So an admin's address, or a name resolving to one, still reaches this pod's loopback,
  every ClusterIP and the router's administration page. **Link local is refused**, after
  resolution rather than on the text, which is the one range that is never a household's
  own server and is where the cloud metadata endpoint sits; see the catalogue requests
  section above for how, and `backend/opds.py` for what else bounds this door. **An admin
  chooses the address and any member can make the request**, so an admin gains a capability
  no other setting on their list gives them. No bytes of the response are echoed, though
  its status code is, and so are the titles and authors parsed out of it, which makes the
  door a small oracle rather than a blind one.
- **The OAI-PMH repository an admin names is fetched by this server, with no host
  allowlist**, under the OPDS door's household policy and for its reason: migrating off
  another system on the same network is the case the harvester exists for. So the same
  reach follows, loopback, every ClusterIP and the router included; link local is refused
  after resolution, and a link local literal at the write too. Unlike the OPDS door, **only
  an admin can start a run**, one at a time. Each response is bounded by the catalogue door's
  byte cap and timeout, a run by its page, record and wall clock caps; `backend/harvester.py`
  holds them. What the repository sends reaches the admin and the catalogue only as the name
  it gives itself, shown in the preview, and as the records read out of it, which become
  public Books nobody added. Nothing else of a response is echoed but its status code and
  an OAI-PMH error code when it is one of the protocol's own, so only a response that
  parses as OAI-PMH and as MARCXML or Dublin Core yields its text, and against any other
  address the door is a small oracle rather than a blind one.
- **A login stored for a household OPDS server can travel in the clear.** http is admitted
  and https is not required, because these servers rarely carry a certificate, so a login
  stored for an `http` feed travels as `Authorization: Basic` in the clear on the
  household's own network.
- **No account lockout.** The login limiter bounds guessing; nothing disables an account
  after a run of failures, deliberately, because a limiter keyed on a caller supplied
  username is a lockout somebody else can trigger.
- **No endpoint deletes or renames an account**, test accounts included. Removing a member
  means deciding what happens to the books they added, the loans they are part of and the
  notes and quotes they wrote, which is a larger decision than this feature. The cost is
  that every test account ever made is permanently in the **"Loan to…" picker**, which is
  the member list and which every member uses, so a typo made once is a name everybody
  picks past forever.
- **A renamed test account tells nobody.** The automatic rename above is a WARNING in the
  log and nothing in the app. Under proxy a session switched into it corrects itself,
  because `/auth/me` is the identity; under `ldap` and `local` it does not, since the top
  bar reads the account stored beside the token, so it keeps saying `alice` until that
  person signs in again. Pre-existing for any username change, and this is the first
  username change nobody asked for.
- **Username matching is case-sensitive**, in SQLite and in this app. A test account
  `Alice` and a directory identity `alice` are two accounts, so they coexist without the
  rename ever firing. Nothing is merged and nothing leaks; the two simply sit side by side
  in the member list.
- **Two directory identities signing in at the same instant** can both pick the same freed
  name and one of them gets an `IntegrityError`, which is a 500 and a retry, not a wrong
  answer.
- **Behind a reverse proxy the login limiter keys on `username|<proxy address>`**, so an
  anonymous caller who guesses a test account's name can spend that key's budget and leave
  an admin unable to switch to it for a minute. Denial only, and the shape is the one
  `/auth/login` has always had.
- **No audit log.** Deleting a book leaves no trace of who did it, and on a shared shelf
  any member can.
- **Any member can exhaust the custom field allowance, and only an admin can undo it.**
  Defining a field is additive and open to everyone, deleting one is admin only, and there
  are 25 of them: 25 requests deny the whole feature library wide, the 26th answers 409, and
  the member who made them gets 403 on the delete. Renaming does not have that shape, and
  **the admin is not the valve for it**: a member may rename their own fields, and the admin's
  rename is gated on `Fields.addressable` where the delete is deliberately ungated. So a
  grabber who defines 25 and keeps every value on their own private books holds every label
  against everybody, an admin included, since the resolver answers 404 before the admin arm is
  reached. The only verb that reaches such a field is the delete, which destroys every value
  under it. That is **denial, not disclosure**, and it
  is a different question from the define/delete asymmetry argued above, which is about who
  may destroy content. Anybody who would do it can also delete every book on the shelf, which
  is the bullet above; it is here because a reader auditing the asymmetry will ask.
- **The overdue reminder is not retried with a backoff.** A run where nothing delivered
  leaves `notified_at` alone and the next hourly tick tries again, so a receiver that is
  down for a day sees one attempt an hour and no queue. There is no dead-letter, and the
  standing record is `SettingKey.SENDER_HEALTH` rather than a retry policy.
- **One channel delivering stamps the loan for all of them.** `notified_at` records that
  the loan was chased, and it was, so a broken webhook beside a working Telegram chat means
  that batch never reaches the webhook. The alternative, stamping only on a clean sweep,
  repeats the identical list hourly on the channels that work, which is the behaviour
  people switch off. The failed channel is named in `senders` and in the health record.
  **Only a sender that pushes may stamp it**, which is why the in app channel does not: it
  is on by default and delivers nothing, so counting it would stamp every loan on every run
  and cut the three that do push from one attempt an hour to one per reminder interval,
  seven days by default.
- **The patron email keeps its own stamp, `patron_notified_at`.** The channels share one
  audience, the household, so one of them delivering is the household told; a patron is a
  second audience, and sharing the stamp would let a digest that delivered silence a patron
  whose mail failed, or the other way round, for the whole interval.
- **One channel failing, in any way, does not stop the others.** A sender's refusal, its
  transport failure and any other exception it raises are all that channel's outcome: the
  senders after it still run, the loans the earlier ones delivered are still stamped, and
  the run is still recorded. The limit is everything outside a sender, which is selecting
  the loans, building the digest, stamping and committing: a failure there belongs to no
  channel, stops the run, records nothing, and on the hourly run reaches only the container
  log. A cancellation is not caught, so stopping the app still stops a send.
- **A channel that has been failing is reported, and the bar for interrupting somebody is
  deliberately high.** This used to be a gap and was the wrong disposition: for a household
  running the published image, "read the container log" is not a worse form of alerting, it
  is the absence of one. `run_digest` now records the last outcome per sender into one
  settings row, so a failure survives the run that produced it and the record does not
  depend on an admin pressing "Send now" before the ticker gets there. What is still a
  judgement rather than a fact is when to say a channel is **broken**: a refusal the app
  decided itself (`NO_URL`, `MISCONFIGURED`, all raised before a socket is opened) is
  reported at once, so is a failure the code does not anticipate (`UNEXPECTED`), and a
  transport failure only after 24 hours and at least two consecutive failures. One failed
  send is a network; every send failing for a day is a configuration, and a design that
  cannot tell them apart is one a household switches off. A channel attempted once every
  reminder interval therefore waits a whole interval, until its second failure, to be called
  broken, which is the price of not crying wolf.
- **A channel's record is cleared by any write to that channel's settings.** Not by the
  on/off switch alone: `notifications._CONFIGURED_BY` owns every row that configures a
  sender, and `routers/settings.py`'s `_store` drops the record whenever one of them is
  written. That is the exit from a standing failure, and it is the only one, so it has to
  cover the write that actually repairs the channel. Replacing an expired bot token, or
  correcting a mail server, port or encryption choice, is not a toggle. The reminder
  interval is deliberately outside it: it says how often a loan is chased, not whether a
  channel works.
- **A record is not cleared by time, and nothing else clears it.** A run only records the
  senders it **attempted**, and a run with nothing overdue attempts none, so a household in
  its steady state produces no evidence either way. `_is_broken` measures against a
  `failing_since` that only grows. So a channel that failed and then silently recovered goes
  on being reported until somebody writes to its settings; the line under the switch names
  the date of the last attempt so a reader can see how old the evidence is. There is no
  "test this channel" button, and adding one is a feature rather than a fix.
- **The health record is a settings row, so a restore brings back an older one.**
  `SENDER_HEALTH` lives in `settings`, which `backup._TABLES` already covers, so it needs no
  new table and no new manifest entry. What it inherits is the archive's age: a restore can
  reinstate a record describing runs that happened before the backup was taken. Writing to
  the channel's settings clears it; a later tick overwrites it only if that tick had
  something to send.
- **The health record holds a failure's own sentence, and those sentences are curated.**
  `detail` is either a fixed string, one per reason that is not a refusal ("The destination
  could not be reached."), or the message from a refusal, and every refusal in `mailer.py`
  and `notifications.py` names the shape of what is wrong rather than the value: "The
  Telegram bot token is not a bot token", never the token. It is admin only regardless.
- **The backup carries the app's own secrets sealed, as it carries catalogue credentials.**
  `mail_password`, `telegram_bot_token`, `overdue_webhook_secret` and `google_books_api_key`
  (`settings_store.SECRET_KEYS`) are sealed at rest under `endpaper/v2/app-setting/<name>`,
  so `endpaper.json` holds envelopes for them and the key is never in it. A restore under
  the same key opens them; under another key, or none, each is listed on the settings
  screen to be entered again. Until then a sender refuses rather than sending without it (no
  unsigned webhook, no mail login without its password), and Google Books reads as not
  ready. A write with no key is refused.
  **One residue, by the owner's decision**: a secret written before the deployment had a
  key stays plaintext, readable, until a key exists, and is sealed when one is made, a
  phrase is entered, the app starts with one, or a restore runs with one. Until then an
  archive from such a deployment carries it as typed. A deployment that would rather not
  carry them at all can pin them through the environment, where they are never written to
  a settings row.
- **A hung mail server costs a worker thread, not the ticker.** `asyncio.to_thread` cannot
  be cancelled, so `MAIL_DEADLINE_SECONDS` bounds the coroutine and leaves the thread to
  expire on its own socket timeout. What it guarantees is that the hourly run and
  `POST /api/loans/overdue/notify` are never held by it.
- **Reading progress is not hidden by a private book's owner from themselves.** The log is
  personal and filtered on `user_id`, so nobody sees anybody else's, but a member's own
  entries on a book they later lose access to (a book somebody else made private) are
  excluded from `pages_by_month` along with the book. The rows stay.
- **`/api/users` is readable by every member**, exposing usernames and the admin flag. It
  has to be, for the "Loan to…" picker. Test accounts appear in it like any other account,
  because that is what they are; the list of which accounts are test accounts is admin only.
- **Rate limits reset on restart**, and are per-process.
