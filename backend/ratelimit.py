"""Rate limiting for the credential endpoints, bulk import and metadata lookups.

/auth/login and /auth/register are limited because the thing worth bounding is
the number of guesses someone can make at a token. The library import is
limited for a different reason: it is authenticated, but one call parses a whole
file and writes thousands of rows inside a single transaction, so a member
firing them back to back holds the one SQLite writer against the library. The
metadata routes are limited for a third reason again: the cost of a call lands
on somebody else's server.

**Why this is hand-rolled rather than slowapi.** The useful key for a login
limit is the *username being attempted*, and a middleware-style limiter cannot
see it: its key function runs before the request body is parsed. Keying on the
source address instead is worse than it looks here, because the app sits behind
a reverse proxy: every request appears to come from the proxy, so the limit is
either effectively global or depends on `X-Forwarded-For`, a header the client
sets and can therefore rotate to evade the limit. A username cannot be rotated:
it is the thing being attacked. So that check happens inside the handler,
where the username is known.

**That is a rule about a key, not about this module**, and the sentence above
said "the check" while the module holds two shapes. `public_catalogue_limiter`
is charged inside `routers.public.public_reader`, a router level dependency at
two routers, because its key is the source address and an address is known
before anything is parsed. The export and backup counters below are a third
case again: their key is the **authenticated** username, which a dependency
could also see, and they are still charged in the handler body. Why is at
their sites, and it is a security property rather than a style one.

Storage is in-process, which suits a single-container, single-worker app: there
is no second process to share counters with. Restarting clears the windows,
which is an accepted tradeoff for not adding Redis to a catalogue this size.
"""

import hashlib
import hmac
import ipaddress
import secrets
import time
from collections import deque
from dataclasses import dataclass
from typing import Final

from fastapi import HTTPException, Request, status


@dataclass(frozen=True)
class RateLimit:
    """`max_attempts` within a rolling window of `window_seconds`."""

    max_attempts: int
    window_seconds: int


# Generous enough that someone mistyping a password is unaffected, tight enough
# that guessing is hopeless: 10 tries a minute is ~14k a day against a single
# account, against a keyspace that dwarfs it.
LOGIN_LIMIT = RateLimit(max_attempts=10, window_seconds=60)
REGISTER_LIMIT = RateLimit(max_attempts=5, window_seconds=3600)

# Asking for a one time code, whichever flow is asking.
#
# **One budget across account verification and password reset, deliberately.**
# They are the same act: somebody with no session asks for a code to be produced.
# Splitting the counter would let a caller spend five of each, which is the thing
# a shared counter exists to prevent, and it is the argument `AUTHORITY_LIMIT`
# already makes for not splitting itself by route.
#
# Charged twice, on two different keys, and the owner named both cases on issue
# #105: a per address limit alone lets a botnet queue a hundred requests against
# one member, and a per account limit alone lets one address work through the
# roster slowly.
#
# **The account key is caller chosen, so this is a denial of service on
# recovery**, and that is stated rather than argued away. It is the shape
# `login_key` already has, `MAX_TRACKED_KEYS` refuses rather than evicts so the
# table cannot be used to unpin somebody, and what bounds the damage is that the
# thing being rationed is already bounded: at most one live request exists per
# account however many times it is asked for, so a flood buys an attacker
# nothing except the hour a member has to wait.
#
# **The wider residual, stated because it is a property of this window rather
# than of the key.** `MAX_TRACKED_KEYS` refuses an unseen key at capacity rather
# than evicting a live one, and this window is 3,600 seconds, so 4,096 distinct
# account keys held live deny recovery to every account not already tracked, for
# an hour. Filling them takes 4,096 requests spread over about 820 addresses at
# five each. Refusing rather than evicting is still the right call, for the
# reason `SlidingWindowLimiter.check` gives: every eviction policy lets an
# attacker choose which key leaves.
RECOVERY_REQUEST_LIMIT = RateLimit(max_attempts=5, window_seconds=3600)

# Guessing a one time code. Sixty bits against ten tries an hour, so the
# keyspace is not what is doing the work here and this is: an approved reset code
# lives one hour, which is ten guesses at 2**60.
#
# Keyed like a login, `username|address`, rather than on the account alone. A
# code is the last step of getting back into an account, so an account-only key
# would let anybody lock a member out of the recovery they had just been granted.
RECOVERY_CODE_LIMIT = RateLimit(max_attempts=10, window_seconds=3600)

# A patron's invite code tried at the join page (owner, Q64). **Only a refused
# code counts**, so a busy invite day spends nothing, and the ceiling is high
# because the key is the address and, behind the proxy patron accounts need,
# every patron shares one, which a low ceiling would let any stranger hold shut
# for the whole library. Brute force is not what this bounds; the keyspace is. A
# week at 300 an hour is about 50,000 guesses against 2**60, about 4e-14 per
# live code, and a refusal costs one indexed lookup: bcrypt runs only past a
# live code.
PATRON_JOIN_LIMIT = RateLimit(max_attempts=300, window_seconds=3600)

# A patron's failed sign ins from one address, whatever the names (826 design,
# section 5): one password sprayed over many names, which the per name rest and
# hold never see. **Only a failure counts**, for `PATRON_JOIN_LIMIT`'s reason:
# behind the proxy patron accounts need, every patron shares one address, so a
# count of every sign in would refuse a library's own patrons on a busy evening.
# Sized as the join is, for a whole library's typing mistakes in an hour, and the
# deployment page at 100 failures an hour fires well before it, so a stranger
# holding sign in shut for the library is seen. It bounds one address's bcrypt
# work and its guesses, not a spray from many addresses, which the common
# password list and the page answer.
PATRON_SIGN_IN_FAILURE_LIMIT = RateLimit(max_attempts=300, window_seconds=3600)

# A patron's forgotten password form, every request counted, since no answer
# says whether one matched. **Sized as the join is, not as a member's
# `RECOVERY_REQUEST_LIMIT`**, for `PATRON_JOIN_LIMIT`'s reason: behind the proxy
# patron accounts need, every patron shares one address, and five an hour would
# let any stranger hold the form shut for the whole library. A mailbox is
# bounded by `patron_access.RESET_MAIL_EVERY`, in the database; this bounds one
# address's work.
PATRON_RESET_REQUEST_LIMIT = RateLimit(max_attempts=300, window_seconds=3600)

# A signed in patron asking for titles to be put aside, every ask counted,
# refused or filed. **Keyed on the patron, never the address**, for the join's
# reason. Each filed ask takes a copy off the shelf for everybody else, so this
# bounds the churn of asking and withdrawing that `circulation.may_file`'s
# count alone does not. Four times the default rule's five live requests
# (`circulation.DEFAULT_RULE`), not the typed card's five (design 2 of ticket
# 825, section 6): at five, a patron filling their live limit met a 429 at the
# sixth ask instead of the limit's own words, and a refused ask counts too.
# **Fixed, not read off the terms**: an admin may type a request limit of
# twenty or more, and a patron filling that one meets the 429 first and fills
# it over more than an hour.
PATRON_REQUEST_LIMIT = RateLimit(max_attempts=20, window_seconds=3600)

# A signed in patron keeping titles on their own private list (ticket 886),
# every add counted, an idempotent one too, keyed on the patron for the join's
# reason. `models.PATRON_LIST_MAX` bounds what is stored, not how often: without
# this a session could keep and remove in a loop, a commit each. Removals are
# not counted, since each needs an add first. **Its own table, not the
# request limit's**: keeping a title takes nothing off the shelf, so a patron
# browsing may keep many more than twenty an hour without losing an ask.
PATRON_LIST_LIMIT = RateLimit(max_attempts=120, window_seconds=3600)

# A signed in patron reporting a problem with a record (ticket 887), every
# report counted, sent or refused. **Keyed on the patron**, for the join's
# reason. Each report is a row staff must read and clear by hand, so five an
# hour bounds how fast one session can fill the Maintain page's list.
RECORD_REPORT_LIMIT = RateLimit(max_attempts=5, window_seconds=3600)

# A signed in patron starting an OpenAthens session (ticket 916), every ask
# counted before the outbound call, sent or refused. **Keyed on the patron**,
# for the join's reason. Each ask is one POST to OpenAthens under the library's
# own API key, and OpenAthens may throttle or suspend a key that is looped,
# which takes OpenAthens away from every patron. Thirty an hour is generous: a
# session lasts hours, and a patron reaches the page a few times a day.
OPENATHENS_SESSION_LIMIT = RateLimit(max_attempts=30, window_seconds=3600)

# A signed in patron suggesting a title to buy (ticket 879), every suggestion
# counted, stored or refused. **Keyed on the patron**, for the join's reason.
# Each is a row staff must read and decide, so five an hour bounds how fast one
# session fills the Maintain page's list, as `RECORD_REPORT_LIMIT` does.
SUGGESTION_LIMIT = RateLimit(max_attempts=5, window_seconds=3600)

# A card number typed at a Lectern to ask for a title (Q131), every ask counted
# before any lookup, so the count says nothing about the card. Four counters,
# the three of section 6 of the third design of ticket 825 and the owner's cap
# on filings (Q292). **Per Lectern, keyed on the device, never the address**,
# for `VISIT_LIMIT`'s reason: thirty in a quarter hour is a queue of visitors
# at one screen and not a script.
LECTERN_REQUEST_LIMIT = RateLimit(max_attempts=30, window_seconds=900)
# **Per card, keyed on the number typed whether or not a patron carries it**, so
# a refusal here is the same for a held card and an unheld one. Five an hour
# bounds what a stranger holding a known number can file in its holder's name.
TYPED_CARD_LIMIT = RateLimit(max_attempts=5, window_seconds=3600)
# **Unknown numbers per Lectern.** Every ask is counted at the door and given
# back once a patron is found to carry the number, so asks sent together count
# while they are in flight. The tenth unknown in an hour closes the typed door
# at that Lectern for a whole hour and pages the admins once
# (`SlidingWindowLimiter.close_if_full`). It bounds guessing: ten guesses an
# hour at 10^4 cards in 10^9 minted numbers hit about once in 10^4 hours. It
# does **not** bound a dense legacy range, where a guess hits and counts
# nothing here; the next counter does.
LECTERN_UNKNOWN_CARD_LIMIT = RateLimit(max_attempts=10, window_seconds=3600)
# **Typed card filings per Lectern** (Q292): every ask whose number a patron
# carries, whatever it then files. The twentieth in a day closes the typed door
# at that Lectern until the next midnight in the library's zone, UTC's where
# none is set ("until the next day", Q292), and pages the admins once. It
# bounds what a script filing in strangers' names reaches, a dense legacy range
# included (Q159), where the holder's mail arrives after the copy is set
# aside. Counted at the door and given back for a number nobody carries, as the
# one above.
LECTERN_TYPED_FILING_LIMIT = RateLimit(max_attempts=20, window_seconds=86400)
# A signed in patron changing their own email address (825 phase 26): each ask
# mails a code to an address the patron typed, so this bounds how often the
# library's own server can be made to mail a stranger, and each confirm
# bounds guesses at the code. **Keyed on the patron**, `ask:<id>` and
# `confirm:<id>`, for the join's reason. Ten an hour leaves a patron who
# mistyped the address, or the code, room to try again.
PATRON_EMAIL_LIMIT = RateLimit(max_attempts=10, window_seconds=3600)

# A patron's due dates feed, fetched by a calendar app with no session (ticket
# 881). **Every fetch of a live feed counts against its account**, `feed:<id>`,
# so an address that leaked and is hammered costs one loans query every twelve
# seconds at most, while a calendar app polls every few minutes at its
# quickest. **A secret that opens nothing counts nowhere**, as the validation
# door's does: it is 256 random bits, so the keyspace stops guessing, and a
# miss costs one indexed read. An address key would let a stranger hold every
# feed shut for as long as they kept fetching, since behind the proxy patron
# accounts need every calendar service shares one address.
DUE_FEED_LIMIT = RateLimit(max_attempts=300, window_seconds=3600)

# An import parses a whole file and writes thousands of rows inside one
# transaction, which holds the single SQLite writer for its duration. Nobody
# migrates a library twice in a minute; somebody firing them back to back would
# wedge the database for everyone else.
IMPORT_LIMIT = RateLimit(max_attempts=3, window_seconds=60)

# A metadata search asks every search source at once, and a lookup can reach
# any lookup source, the first two at once and the rest in turn until one
# answers. Those with a remit are asked only about ISBNs in their own registration
# groups, all `978` groups and no group in two remits. So in the default order a
# `978` ISBN whose group this build can name reaches the sources without a remit
# and one with, while a `979` ISBN, or one whose group it cannot name, can reach
# every one. Either then
# reaches every catalogue an admin picked from the registry, which a lookup asks
# last on any ISBN the rest missed, and whose own limits nobody has measured, so
# this limit is what bounds them. Each
# Z39.50 catalogue a lookup reaches puts a search again at most twice
# when the catalogue refuses it as a temporary error, and some search a
# second time, with the ten digit form, when the first search misses, so one of
# them takes at most six searches on one connection. These count catalogues, not
# requests: a catalogue may take more than one request to answer. The library
# runs or pays for none of them. One member holding the scan page open with a
# script behind it would spend somebody else's quota and put this deployment's
# address in front of their rate limiter, which is a way to lose metadata for
# everyone. Sixty a minute is far above scanning a shelf by hand and far below
# what would be noticed upstream, with one exception: the Slovak National
# Library closes a connection once about eight have arrived from one address
# within a minute. That is per address, not per member, so every member and
# every lookup, refresh and enrichment counts towards it together: it is met by
# `978-80` books, and by `979` ones or any whose group cannot be named, that the
# leading pair misses, and past it the SNK is reported unavailable for some of
# them. `metadata`'s block for it measures it.
METADATA_LIMIT = RateLimit(max_attempts=60, window_seconds=60)

# The authority files are not the catalogues and their published budget is much
# smaller, so they get their own limit rather than sharing `METADATA_LIMIT`.
#
# lobid's usage policy records **30 complex searches a minute** for the whole of
# its service, and one call to `GET /authors/authority` is one such search.
# `METADATA_LIMIT` is 60 a minute **per member**, so the route ran at twice a
# published budget with one member and further past it with two. That is the
# failure `METADATA_LIMIT`'s own comment describes: putting this deployment's
# address in front of somebody else's rate limiter.
#
# Ten a minute per member, across **two** routes rather than one.
# `GET /authors/authority` spends one, and since 2026-08-28 so does
# `POST /authors/identifiers`. So tidying one author costs two, not one, and
# ten is five authors a minute rather than ten lookups.
#
# **What one of those two spends upstream is not one request, and this comment
# used to imply it was.** It said the confirmation "now reads the confirmed
# record back to keep the cross references it carries", which describes one
# lobid fetch. A confirmation is up to **eight** outbound requests across three
# hosts: one lobid record, four Wikidata (`authority._cross_check` compares
# `P214` and `P213` on the resolve branch, so it is the item lookup, the
# description and two claims), and up to three to VIAF for the six national
# library numbers a GND record does not carry. At ten a minute that is up to
# eighty.
#
# **It is still not raised or split, and the reason is which supplier publishes
# a number, not which one takes the most traffic.** Those are different
# questions and an earlier version of this comment ran them together, saying the
# other two "ride under" lobid. They do not. Per member per minute at this
# ceiling, worst case by route:
#
#   ten lookups, resolve branch   lobid  50   Wikidata 200   VIAF   0
#   ten lookups, search branch    lobid  10   Wikidata 100   VIAF   0
#   ten confirmations             lobid  10   Wikidata  40   VIAF  30
#
# So **lobid is the lightest of the three and Wikidata the heaviest by far**,
# and the ceiling is sized on lobid anyway because lobid is the only one of the
# three that states a budget to be sized against (ORCID states one too, and is
# asked only where the national files found nobody: `docs/security.md` has its
# row): Wikidata asks for a user agent and a
# reasonable rate rather than a number, and VIAF publishes neither and serves no
# `robots.txt` at all. Sizing on the one supplier that can be exceeded
# measurably, and staying well inside it, is what keeps the two unmeasured ones
# modest as a consequence rather than by assertion.
#
# Splitting the counter would let a member spend ten confirmations *and* ten
# lookups a minute, which is the thing this single counter exists to prevent.
#
# **Not raised to compensate, and the reason is which of lobid's two budgets
# binds.** Its policy allows 6,000 simple lookups a minute and 30 complex
# searches. A confirmation is a record fetch by key, which is a simple lookup and
# is nowhere near anything; a search is a complex one. This counter cannot tell
# them apart, so its ceiling has to be sized for the search: at ten, three
# members searching flat out are 30 and exactly at lobid's figure, and at twenty
# they would be double it. The cost of that is a member working through a long
# list waiting a minute, and the alternative is a stranger's rate limit.
AUTHORITY_LIMIT = RateLimit(max_attempts=10, window_seconds=60)

# One run of the cover backfill fetches up to a hundred images from the same two
# services the metadata limit protects, and it is the one call here that a
# member would reasonably press twice in frustration while the first is still
# running. Six a minute leaves a large library repairable in a few minutes and
# stops a held-down button becoming a fan-out at the image services.
COVER_BACKFILL_LIMIT = RateLimit(max_attempts=6, window_seconds=60)

# One run of the store identifier backfill resolves up to
# `routers/books.MAX_IDENTIFIER_BACKFILL` Google volume ids, one metered request
# each, so this is the only limit here whose ceiling is a **bill** rather than
# somebody else's patience.
#
# **Its own counter rather than `METADATA_LIMIT`, because the two are different
# units.** One metadata call is one book; one call here is fifty. Sharing the
# sixty a minute would put this route at 3,000 volume requests a minute against a
# key whose free daily quota is a four figure number, and would let a backfill
# exhaust the counter that scanning a barcode depends on.
#
# **Its own counter rather than `COVER_BACKFILL_LIMIT`, though the number is the
# same one.** That one is sized against two free image services and this one
# against a metered key, so they answer to different suppliers and would move
# for different reasons; sharing a counter would also make a cover repair and a
# metadata repair ration each other for no reason a member could see.
#
# Six a minute is **300 metered volume requests a minute per member**, five
# times what `METADATA_LIMIT` can spend at the same supplier, which is the
# figure to argue with rather than the six. It is a large store import
# resolved in a few minutes and a rate a person pressing a button cannot
# exceed by accident, and it is not self limiting: a book Google has no
# volume for stays a candidate and the cursor returns to 0 at the end of
# the library, so the run repeats for as long as somebody presses.
IDENTIFIER_BACKFILL_LIMIT = RateLimit(max_attempts=6, window_seconds=60)


# The public catalogue, and it is the only limit here whose caller holds no
# session at all. Everything else on this list is either a credential endpoint
# or an authenticated member spending somebody's resources; this one is the
# first surface in the app a stranger can reach, so it is the first that can be
# scraped.
#
# **Keyed on the source address, which is the weakest key in this module**, for
# the reason `client_address` states: X-Forwarded-For is not trusted because the
# client sets it, so behind a reverse proxy every public reader collapses into
# one bucket and this is closer to a global cap than a per client one. That is
# the honest description and it decides the number rather than being an excuse
# for it. A global cap has one failure mode, which is that one scraper can ration
# the catalogue for everybody, and one virtue, which is that it bounds what the
# deployment serves however many addresses the scraper has.
#
# 120 a minute is far above a person reading: a catalogue page is one request
# and a detail page is one more, so a reader turning a page every half second
# stays inside it.
#
# **It does not stop a scrape of the listing, and an earlier version of this
# comment claimed it did while stating the number that refutes it.**
# `MAX_PAGE_SIZE` is 200, not the 50 that comment used, so a catalogue of 3,000
# records is **15 requests** and finishes inside one window. What the ceiling
# actually bounds is the **record by record** read, which is one request per
# book: 3,000 records is 25 minutes of sustained 429s in somebody's logs rather
# than a quiet copy.
#
# That asymmetry is deliberate rather than tolerated. The listing is what the
# catalogue is **for**: a published catalogue is a public document, and rate
# limiting the act of reading it in bulk would be limiting the feature. The
# per record path is where the cost is, because it is one query and one
# serialisation each, and it is the one an indiscriminate crawler takes.
PUBLIC_CATALOGUE_LIMIT = RateLimit(max_attempts=120, window_seconds=60)


# `GET /api/books/export`, and the unit is **one whole walk of one member's
# visible shelf**: `_export_pages` reads `marc.EXPORT_PAGE_RECORDS` rows at a
# time and each writer serialises a page at a time, so the peak is bounded,
# but a worker thread and a database session are held for the life of the
# response and the walk is one query per page from end to end.
#
# **Its own counter rather than sharing with the backup below, because they
# are different units.** This is a member reading their own shelf and that is
# an administrator materialising the whole database; sizing them together
# means sizing a routine act against a rare one, and a member exporting twice
# would ration the administrator's backup. That is the argument
# `IDENTIFIER_BACKFILL_LIMIT` already makes for not sharing
# `COVER_BACKFILL_LIMIT`. It cost one row in the documentation table and one
# word in that table's guard, which is a price rather than a reason.
#
# Five a minute, because a member comparing every format the menu offers
# spends one start on each, and five leaves at least one retry over that
# without touching anybody using the feature; past it somebody is looping.
# `tests/test_ratelimit.py::TestTheExportDoorIsRationed` fails when a format
# added to `ExportFormat` leaves no retry.
#
# **What this does not bound, stated here because a counter reads as though it
# bounded all three.** It counts *starts*, not responses in flight, so five
# concurrent walks by one member are inside it and nothing counts across
# members at all. The resource paging lengthened the hold on is the worker
# thread and the session, and bounding that is a concurrency limit rather than
# a rate limit. See `routers/books.export_books`.
EXPORT_LIMIT = RateLimit(max_attempts=5, window_seconds=60)

# `GET /api/backup`, and the unit is **one build of the whole database and
# every cover image**, assembled in one pass and held in memory as `bytes`
# before a byte is sent. Every start is that, whatever the archive weighs.
#
# Three a minute. Nobody takes two backups in a minute deliberately; three is
# the impatient second click plus one, and past it somebody is looping.
#
# **It bounds how often an archive is built, and neither how large one is nor
# how many are built at once**, and the first of those has no bound anywhere:
# `routers/backup.MAX_ARCHIVE_BYTES` is the *restore* upload cap and is not
# read on the way out. Said again at `routers/backup.download_backup`, because
# that is where somebody reads the limit and concludes the download is capped.
BACKUP_LIMIT = RateLimit(max_attempts=3, window_seconds=60)

# `POST /api/labels/plan` and `/pdf`, one counter over both, and the unit is
# one layout of at most 500 copies (`schemas.labels.LabelRequest`): every
# label's text measured against its stock at several type sizes, and on the
# PDF door every label drawn into bytes held in memory. The cost is this
# deployment's own CPU, the export row's reason.
#
# Thirty a minute on the PDF door, which prints once per job; past thirty
# somebody is looping. **The plan has a counter of its own**, because the print
# dialog asks for a plan each time a member changes the stock, the scheme or
# the start position, and on one counter that spent the ration the print
# needed: the member then met a 429 on the one request they meant. Measured on
# 500 copies on 2026-11-27 (one run in a suite pod): the layout the plan does
# alone took 0.08 s for item labels and 0.03 s for spines, and the PDF door
# adds 0.20 s and 0.04 s to draw them, so a plan is about a quarter to a
# half of a PDF request and draws nothing. Ninety a minute puts the plan
# door's worst case at about 7 s of CPU a minute for one member (item labels,
# 90 at 0.08 s), under the PDF door's 8.4 s (30 at 0.28 s), so the split adds
# a second budget of that size and no more. Keyed on the member, charged in the handler body for the export
# counter's reason (`routers/labels.py`).
LABEL_LIMIT = RateLimit(max_attempts=30, window_seconds=60)
LABEL_PLAN_LIMIT = RateLimit(max_attempts=90, window_seconds=60)

# The admin's **test this source** action, and the unit is one lookup sent to a
# third party's catalogue on demand. Unbounded, that button is a request
# generator with a friendly label (owner, ticket 148), so it is bounded even
# though every caller is an admin.
#
# **Keyed on the deployment, not on the admin**: the cost lands on the
# catalogues, and two admins pressing in turn are still one server asking. Ten
# a minute tests every source this build ships inside a few minutes and keeps
# a held key from becoming a stream at one host.
SOURCE_TEST_LIMIT = RateLimit(max_attempts=10, window_seconds=60)

# The heading field asks once per pause in typing, and each ask reads the local
# vocabulary copy and nothing outside it, so the cost is this server's own. Two a
# second per member covers a cataloguer typing against the client's debounce;
# what it stops is a script holding the one SQLite connection with prefix scans.
HEADING_SUGGEST_LIMIT = RateLimit(max_attempts=120, window_seconds=60)

# Showing a station's code, and the unit is one live secret that turns into a
# credential for whoever photographs it first. Every caller is an admin, so
# this is not about guessing: it bounds how many live codes a held session or
# a looping script can put into the world, and five a minute is one per shelf
# phone in a busy morning. Keyed on the admin.
STATION_ENROL_LIMIT = RateLimit(max_attempts=5, window_seconds=60)

# Redeeming a station's code, the one station route reachable with no session.
# The secret is 256 random bits, so the keyspace is what stops guessing and
# this is not; what it bounds is the database work an unauthenticated caller
# can ask for. Keyed on the source address, which behind a reverse proxy is
# one key for everybody: a flood then delays every station's enrolment by a
# minute, which costs an admin showing the code again and nothing else.
STATION_REDEEM_LIMIT = RateLimit(max_attempts=10, window_seconds=60)

# A device asking to be joined, with no session. Two bounds, each protecting
# something different. `stations.MAX_WAITING_ASKS`, with each ask lapsing after
# `stations.ASK_TTL`, is the real one: it caps the rows a stranger can fill at
# twenty, and since nobody approves a stranger's ask, at 120 in an hour. This
# figure is that hour's worth, so one address can always reach the cap, and
# what it bounds is the database work of an address knocking at a full one.
# Behind a reverse proxy every device shares the proxy's address, so this is
# then the install's figure: sized so a setup day's devices never meet it,
# while a stranger who spends it still blocks asking for up to an hour, and
# showing a code is then the way in.
DEVICE_ASK_LIMIT = RateLimit(max_attempts=120, window_seconds=3600)

# A waiting device polling its ask, every five seconds while it waits. The
# secret is 256 bits, so this bounds database work, not guessing; sized for
# ten devices behind one address polling at once.
DEVICE_POLL_LIMIT = RateLimit(max_attempts=120, window_seconds=60)

# An admin typing a device's code. **Only a wrong code counts**, so approving a
# morning's devices spends nothing. The code is 40 bits and lives ten minutes,
# so what this bounds is a held admin session or a script behind one walking
# the code space: ten misses an hour is about 2**-36 per waiting ask. Keyed on
# the admin.
DEVICE_CODE_LIMIT = RateLimit(max_attempts=10, window_seconds=3600)

# The catalogue in the building, `/api/visit`, and the unit is one request from
# one joined device or one member. **Keyed on the caller, never the address**
# (`auth.VisitCaller.key`): every Lectern in a building sits behind one NAT
# address, and an address key would let one busy terminal starve the rest. The
# public catalogue's figure, for its reason: a reader turning a page every half
# second stays inside it, and a search typed on a touchscreen is debounced.
VISIT_LIMIT = RateLimit(max_attempts=120, window_seconds=60)

# The patron validation door, every check counted, **keyed on the caller, never
# the address**: two proxies behind one address must not share a window, and a
# stranger without a caller's secret never reaches it. What it bounds is bcrypt
# work, one comparison a check at `bcrypt.gensalt`'s default cost, so one caller
# cannot spend the server: 300 a minute is five a second, about 1.6 cores at
# the cost `docs/security.md` measures. Guessing is bounded per patron by
# `patron_access`'s door rest, not here.
PATRON_VALIDATION_LIMIT = RateLimit(max_attempts=300, window_seconds=60)

# The same door per caller and per patron's address, which EZproxy sends as
# `ip=^i` (`routers.patron_validation`). Asked before the caller's window, so
# one source refused here spends none of it: **a stranger typing at the
# proxy's login form fills their own window and not every patron's**. Twenty a
# minute leaves a patron mistyping room; a network a guesser rotates through is
# counted per IPv6 /64.
PATRON_VALIDATION_SOURCE_LIMIT = RateLimit(max_attempts=20, window_seconds=60)


#: How many distinct keys one limiter remembers at once.
#:
#: **A bound, because the key is caller supplied on every limiter in this
#: module** and there was none. `_prune` read through a `defaultdict`, so a key
#: was created on first sight and never removed even once its window had
#: expired: measured, 100,000 distinct keys retained 87,774,824 bytes, 877 bytes
#: each, from one request apiece and without any of them ever reaching a limit.
#: `login_key` is the sharp case, because it embeds the username being attacked
#: and an attacker chooses that.
#:
#: Two things fix it and they cover different cases. Expired keys are dropped,
#: which handles ordinary churn and is nearly all of it. This ceiling is the
#: backstop for a burst **inside** one window, where nothing has expired yet,
#: and at it a key the limiter has never seen is refused rather than admitted by
#: evicting somebody else: see `check`.
#:
#: Measured after the bound, the same 100,000 distinct keys retain **3,744,898
#: bytes** across 4,096 entries, 914 bytes each, with the other 95,904 refused:
#: 23x less, and flat rather than growing. The per key figure is larger than the
#: 877 above because what is retained now is the surviving keys rather than the
#: average of all of them.
MAX_TRACKED_KEYS = 4096


class SlidingWindowLimiter:
    """A rolling-window counter per key.

    A fixed window would let a caller spend its whole allowance at the end of
    one window and again at the start of the next, giving double the intended
    rate across the boundary. This keeps the actual timestamps and expires them
    individually, so the limit holds over any window of the given length.
    """

    def __init__(self, limit: RateLimit, max_keys: int = MAX_TRACKED_KEYS) -> None:
        self._limit = limit
        self._max_keys = max_keys
        # A plain dict, and it was an `OrderedDict` while the order was load
        # bearing. Nothing reads the order any more, and leaving the ordered
        # type in place would advertise a guarantee `_sweep` was wrong to rely
        # on once already.
        self._hits: dict[str, deque[float]] = {}
        # Each key `close_if_full` closed, to the moment it opens again. Empty
        # on every limiter whose caller never closes one.
        self._closed_until: dict[str, float] = {}

    def _prune(self, key: str, now: float) -> deque[float]:
        """This key's hits inside the window, and **nothing left behind**.

        A `defaultdict` here was the whole defect: reading `self._hits[key]`
        created the entry, so every distinct key ever seen was retained for the
        life of the process even when its window had long expired and even when
        the read was a `reset`. A key whose window has emptied is deleted rather
        than kept as an empty deque, because an expired window is not a record
        of anything.
        """
        hits = self._hits.get(key)
        if hits is None:
            return deque()
        cutoff = now - self._limit.window_seconds
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if not hits:
            del self._hits[key]
            return deque()
        return hits

    def check(self, key: str) -> None:
        """Record an attempt for `key`, or raise 429 if it is over the limit."""
        now = time.monotonic()
        self._refuse_if_closed(key, now)
        hits = self._prune(key, now)
        self._refuse_if_spent(hits, now)
        if key in self._hits:
            hits.append(now)
            return

        # A key this limiter is not already tracking. Everything below is about
        # making room for it without ever discarding a record that is still
        # inside its window.
        if len(self._hits) >= self._max_keys:
            # Only at capacity, because the sweep walks the whole table and
            # below the ceiling that walk buys nothing: nothing is being kept
            # out, so a dead key costs one entry until something needs its slot.
            self._sweep(now)

        if len(self._hits) >= self._max_keys:
            # **Refuse rather than evict, and this is the half that took two
            # attempts to get right.** The key space is caller supplied on every
            # limiter here, and `login_key` embeds the attacked username, so an
            # attacker chooses which keys exist. Under *any* eviction policy
            # they can therefore force a chosen key out, their own included:
            # least recently used evicts the key they stopped touching, and
            # oldest window first evicts the key they started with. Both are a
            # bypass wearing a bound's clothes.
            #
            # So a live record is never discarded. When the table is full of
            # windows that have not expired, a key it has never seen is refused
            # instead. That fails closed: the limit on every account already
            # being tracked is untouched, and the cost is that a **new** key
            # waits, for at most one window, while somebody floods. Filling
            # 4,096 live windows is itself visible traffic.
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many attempts. Please wait and try again.",
                headers={"Retry-After": str(self._limit.window_seconds)},
            )

        hits.append(now)
        # The table is in **insertion** order and nothing depends on that.
        # Saying so is the point: an earlier version claimed it was in
        # window-start order and had `_sweep` stop at the first live entry on
        # the strength of it. See `_sweep`.
        self._hits[key] = hits

    def check_without_counting(self, key: str) -> None:
        """Raise 429 if `key` is over the limit, recording nothing.

        For a limiter that counts failures alone: the route asks here first and
        calls `check` once the attempt has failed, so a success spends nothing.
        """
        now = time.monotonic()
        self._refuse_if_closed(key, now)
        self._refuse_if_spent(self._prune(key, now), now)

    def refund(self, key: str) -> None:
        """Give back one of `key`'s hits: an ask counted at the door that proved not to be one this counts.

        **The oldest**, so what is left expires no sooner than the true set
        would have: a refund never opens the window early.
        """
        hits = self._prune(key, time.monotonic())
        if hits:
            hits.popleft()
            if not hits:
                # `pop`, never `del`: a request and a background task share the key
                # unlocked on the threadpool, and a KeyError in `_closing_page` loses a
                # filing already answered 202.
                self._hits.pop(key, None)

    def close_if_full(self, key: str, for_seconds: float | None = None) -> bool:
        """Close `key` from now if its hits fill it; True for the call that closed it.

        **For `for_seconds`, else one whole window**: the filing cap closes the
        door until the library's next midnight (Q292), which only its caller
        can tell, since this clock is monotonic and knows no zone.

        **A fixed span from the crossing, never the sliding window**: a sliding
        window reopens as each hit ages out, so a caller spacing its asks reads
        the moment of every hit off the reopening, and on a count of unknown
        card numbers that says which guesses hit (review of ticket 825 phase
        28). **The hits are forgotten**, so the closure is the only state left
        and the crossing is met once; while closed, `check` answers one
        `Retry-After`, the window, whenever it is asked.
        """
        now = time.monotonic()
        if len(self._prune(key, now)) < self._limit.max_attempts:
            return False
        self._closed_until[key] = now + (self._limit.window_seconds if for_seconds is None else for_seconds)
        self._hits.pop(key, None)
        return True

    def _refuse_if_closed(self, key: str, now: float) -> None:
        """429 while `close_if_full` has `key` closed; a closure that has run out is forgotten."""
        until = self._closed_until.get(key)
        if until is None:
            return
        if until <= now:
            del self._closed_until[key]
            return
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Please wait and try again.",
            headers={"Retry-After": str(self._limit.window_seconds)},
        )

    def _refuse_if_spent(self, hits: deque[float], now: float) -> None:
        """429 when `hits`, already pruned, fill the window."""
        if len(hits) >= self._limit.max_attempts:
            retry_after = int(self._limit.window_seconds - (now - hits[0])) + 1
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many attempts. Please wait and try again.",
                headers={"Retry-After": str(retry_after)},
            )

    def _sweep(self, now: float) -> None:
        """Drop every key whose window has entirely expired.

        **The whole table, with no early exit, and the early exit was a denial
        of service.** It stopped at the first live key on the stated invariant
        that the table is in window-start order so the expired keys are a
        prefix. The table is in **insertion** order, and the two diverge the
        moment a key takes a second hit: `hits[0]` is the oldest *live* hit and
        advances as `_prune` pops it, while an existing key never moves. So one
        resident key that keeps being touched pins the walk at index 0 and every
        dead key behind it becomes unreachable.

        Measured on the version that returned early, `max_keys=8`, a 60 second
        window and **one** key hit every 30 seconds: `t=60` through `t=330` all
        answered a new caller 429 with the table at 8 of 8, and keys 1 to 7 had
        expired at `t=60`. At the shipped ceiling that is 4,096 addresses once
        plus one warm key to make the catalogue refuse every new address, and on
        `login_limiter`, whose key is `username|address` with both halves
        caller-chosen, a sign-in lockout of every member not already in the
        table.

        Walking everything is O(n) and is why the caller only sweeps **at
        capacity**: it is the request that would otherwise be refused that pays
        for the search, and it pays once. Measured at the ceiling with 4,096
        live keys, so the walk finds nothing to drop, which is its worst case:
        **0.306 ms median and 1.262 ms worst** on a refused request, against
        0.0008 ms for a request below capacity, which runs no sweep at all.

        Collected then deleted, because a dict cannot be mutated while it is
        being iterated.
        """
        cutoff = now - self._limit.window_seconds
        dead = []
        for key, hits in self._hits.items():
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if not hits:
                dead.append(key)
        for key in dead:
            del self._hits[key]

    def reset(self, key: str | None = None) -> None:
        """Forget a key's history. Called after a successful login, so getting
        it right does not leave you rationed. With no key, clears everything
        (used to isolate tests from one another)."""
        if key is None:
            self._hits.clear()
            self._closed_until.clear()
        else:
            self._hits.pop(key, None)
            self._closed_until.pop(key, None)


login_limiter = SlidingWindowLimiter(LOGIN_LIMIT)
register_limiter = SlidingWindowLimiter(REGISTER_LIMIT)
import_limiter = SlidingWindowLimiter(IMPORT_LIMIT)
metadata_limiter = SlidingWindowLimiter(METADATA_LIMIT)
authority_limiter = SlidingWindowLimiter(AUTHORITY_LIMIT)
cover_backfill_limiter = SlidingWindowLimiter(COVER_BACKFILL_LIMIT)
identifier_backfill_limiter = SlidingWindowLimiter(IDENTIFIER_BACKFILL_LIMIT)
public_catalogue_limiter = SlidingWindowLimiter(PUBLIC_CATALOGUE_LIMIT)
export_limiter = SlidingWindowLimiter(EXPORT_LIMIT)
backup_limiter = SlidingWindowLimiter(BACKUP_LIMIT)
label_limiter = SlidingWindowLimiter(LABEL_LIMIT)
label_plan_limiter = SlidingWindowLimiter(LABEL_PLAN_LIMIT)
source_test_limiter = SlidingWindowLimiter(SOURCE_TEST_LIMIT)
heading_suggest_limiter = SlidingWindowLimiter(HEADING_SUGGEST_LIMIT)
station_enrol_limiter = SlidingWindowLimiter(STATION_ENROL_LIMIT)
station_redeem_limiter = SlidingWindowLimiter(STATION_REDEEM_LIMIT)
device_ask_limiter = SlidingWindowLimiter(DEVICE_ASK_LIMIT)
device_poll_limiter = SlidingWindowLimiter(DEVICE_POLL_LIMIT)
device_code_limiter = SlidingWindowLimiter(DEVICE_CODE_LIMIT)
visit_limiter = SlidingWindowLimiter(VISIT_LIMIT)
recovery_request_address_limiter = SlidingWindowLimiter(RECOVERY_REQUEST_LIMIT)
recovery_request_account_limiter = SlidingWindowLimiter(RECOVERY_REQUEST_LIMIT)
recovery_code_limiter = SlidingWindowLimiter(RECOVERY_CODE_LIMIT)
# A patron's refused invite codes, keyed `patron:<address>` so it never shares a
# window with a member's code tries. `PATRON_JOIN_LIMIT` says why it counts
# refusals alone.
patron_code_limiter = SlidingWindowLimiter(PATRON_JOIN_LIMIT)
# A patron's failed sign ins, keyed `patron:<address>`; `PATRON_SIGN_IN_FAILURE_LIMIT`
# says why it counts failures alone.
patron_sign_in_failure_limiter = SlidingWindowLimiter(PATRON_SIGN_IN_FAILURE_LIMIT)
# A patron's forgotten password requests, keyed `patron:<address>`.
patron_reset_request_limiter = SlidingWindowLimiter(PATRON_RESET_REQUEST_LIMIT)
# A signed in patron's asks, keyed `patron:<id>`.
patron_request_limiter = SlidingWindowLimiter(PATRON_REQUEST_LIMIT)
# A signed in patron's list adds, keyed `patron:<id>`.
patron_list_limiter = SlidingWindowLimiter(PATRON_LIST_LIMIT)
# A signed in patron's reports of a problem with a record, keyed `patron:<id>`.
record_report_limiter = SlidingWindowLimiter(RECORD_REPORT_LIMIT)
# A signed in patron's OpenAthens sessions, keyed `patron:<id>`.
openathens_session_limiter = SlidingWindowLimiter(OPENATHENS_SESSION_LIMIT)
# A signed in patron's purchase suggestions, keyed `patron:<id>`.
suggestion_limiter = SlidingWindowLimiter(SUGGESTION_LIMIT)
# A Lectern's typed card asks, keyed `lectern:<id>`.
lectern_request_limiter = SlidingWindowLimiter(LECTERN_REQUEST_LIMIT)
# The same asks per number typed, keyed by `typed_card_key`.
typed_card_limiter = SlidingWindowLimiter(TYPED_CARD_LIMIT)
# A Lectern's unknown numbers, keyed `lectern:<id>`; a number a patron carries is refunded.
lectern_unknown_card_limiter = SlidingWindowLimiter(LECTERN_UNKNOWN_CARD_LIMIT)
# A Lectern's typed card filings, keyed `lectern:<id>`; a number nobody carries is refunded.
lectern_typed_filing_limiter = SlidingWindowLimiter(LECTERN_TYPED_FILING_LIMIT)
# A signed in patron's email change, keyed `ask:<id>` and `confirm:<id>`.
patron_email_limiter = SlidingWindowLimiter(PATRON_EMAIL_LIMIT)
# A due dates feed's fetches, keyed `feed:<id>`; `DUE_FEED_LIMIT` says why a miss counts nowhere.
due_feed_limiter = SlidingWindowLimiter(DUE_FEED_LIMIT)
# The patron validation door's checks, keyed `caller:<id>`.
patron_validation_limiter = SlidingWindowLimiter(PATRON_VALIDATION_LIMIT)
# The same checks per patron's address, keyed `caller:<id>:<address or /64>`.
patron_validation_source_limiter = SlidingWindowLimiter(PATRON_VALIDATION_SOURCE_LIMIT)
# SIP2 connections that ended without a login, keyed `sip2:<address or /64>`.
# **Its own table, not `login_limiter`'s**: every SIP2 source that connects
# adds a key before any handshake, and in a shared table enough of them would
# fill `MAX_TRACKED_KEYS` and refuse every member's sign in.
sip2_login_limiter = SlidingWindowLimiter(LOGIN_LIMIT)

#: How much of an IPv6 address names one source: a /64 is one network, and a
#: guesser holding one has its every address.
IPV6_SOURCE_PREFIX: Final = 64


def source_of(address: str) -> str:
    """An address as one source: IPv4 whole, IPv6 by its /64, an IPv4 mapped one as its IPv4.

    **Mapped first**: a dual stack socket reports an IPv4 peer as
    `::ffff:a.b.c.d`, and taking its /64 would put every IPv4 client in one
    source. ValueError for what is not an address.
    """
    parsed = ipaddress.ip_address(address.strip())
    if isinstance(parsed, ipaddress.IPv6Address):
        return _ipv6_source(parsed)
    return str(parsed)


def _ipv6_source(address: ipaddress.IPv6Address) -> str:
    if address.ipv4_mapped is not None:
        return str(address.ipv4_mapped)
    return str(ipaddress.ip_network(f"{address}/{IPV6_SOURCE_PREFIX}", strict=False))


def client_address(request: Request) -> str:
    """Best-effort source address, used only where no better key exists.

    Deliberately does NOT trust X-Forwarded-For: the client sets it, so
    honouring it would let an attacker rotate the header to reset their own
    limit. Behind a proxy this collapses to the proxy's address, making the
    registration limit closer to global than per-client. Acceptable, because
    registration is a rare action and often disabled outright. The patron join
    limit always sits behind a proxy and is sized for that (`PATRON_JOIN_LIMIT`).
    """
    return request.client.host if request.client else "unknown"


def account_key(username: str) -> str:
    """The attacked account alone, with no address beside it.

    The other half of the recovery request limit, and it is deliberately the key
    `login_key` refuses to be: one address working slowly through the roster
    stays under a per address ceiling and is caught here.
    """
    return username.lower()


def lectern_key(lectern_id: int) -> str:
    """A Lectern's key on its own counters: its asks, its unknown numbers, its typed filings."""
    return f"lectern:{lectern_id}"


#: The key of `typed_card_key`, made at import and never written anywhere.
_TYPED_CARD_KEY: Final = secrets.token_bytes(32)


def typed_card_key(card_number: str) -> str:
    """The per card key for a number typed at a Lectern: a keyed digest of it, as the form stores it.

    **Keyed, never a bare hash**: a minted number is eleven digits, so an
    unkeyed SHA 256 of it is inverted in seconds, and a card number is what a
    stranger needs to ask in its holder's name. The key is made at import and
    dies with the process, as the window does. It is the number as
    `schemas.patron.CardNumber` stores it, so `a12` and `A12` spend one window.
    """
    return "card:" + hmac.new(_TYPED_CARD_KEY, card_number.encode(), hashlib.sha256).hexdigest()


def validation_caller_key(caller_id: int) -> str:
    """A validation caller's key in `patron_validation_limiter`, whichever door it asks through.

    One key for the HTTP door and SIP2, so a caller asking through both
    spends one window and gets no second one by switching protocol.
    """
    return f"caller:{caller_id}"


def sip2_login_key(address: str) -> str:
    """A SIP2 connection's source in `sip2_login_limiter`, which counts its connections that never logged in.

    The source alone, by `source_of`, so a client rotating through its /64
    has one window: a SIP2 login names a caller whose secret is 256 random
    bits, so what is bounded is one source's connections and handshakes, not
    guesses at one name. ValueError for what is not an address.
    """
    return f"sip2:{source_of(address)}"


def login_key(username: str, request: Request) -> str:
    """Key on the attacked username, plus the address so that one member
    mistyping their password does not ration the account for everyone."""
    return f"{username.lower()}|{client_address(request)}"
