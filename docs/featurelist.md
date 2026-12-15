# What Endpaper does

A catalogue of the books a library holds, and a record of who has them. Built for a
household's shelves and for the library or archive that has outgrown a spreadsheet.

This is the current feature set, not a roadmap. How to do each of these things is
[the handbook](handbook.md).

**The README's Features section is a one line summary of each item; this is the
complete list.** The difference that matters is the last section: what this app
deliberately does not do. Somebody deciding whether to run it should learn that
here rather than by trying it.

## The catalogue

**A book** records ISBN, title, subtitle, author, publisher, year, description,
cover, page count, language, categories, series name and index, format,
condition, and where it is shelved.

**Adding a book** by ISBN, by barcode scan in the browser, by free text
search, by pointing at the book's own file, or by hand. ISBN lookup chains
several sources so a European or pre-ISBN book still resolves rather than
failing at one provider, and English, German, French, Spanish, Portuguese,
Italian, Greek, Czech, Hungarian and Slovak titles all resolve. Greek and Czech are the clearest case for
chaining them: of 50 Greek ISBNs the other free sources answer 8 between
them and the Greek national catalogue answers 37, and of 50 Czech ISBNs they
answer 10 and the Czech national catalogue answers 49.

**A barcode that will not scan** (damaged, creased, or never printed) is read
from its printed digits instead: the camera reads the ISBN line in the browser,
so no picture leaves the device, and the number read is offered for confirmation
before anything is looked up. A read whose check digit fails is reported as a
misread and offered another read, never a lookup.

**Rapid mode** scans a whole shelf without stopping between books. The batch is
reviewed before anything is written, so a misread barcode is caught before it
becomes a row.

**A list of ISBNs**, pasted or picked as a text or CSV file, joins the same
queue: each is looked up at the pace a folder of files is and waits for the same
review. One list holds at most 500, and none is taken that would leave more than
500 entries waiting for a lookup. An ISBN whose check digit is wrong is listed
back rather than looked up.

**Enrichment** fills a sparse record from an external catalogue on request. It is
always a choice: nothing is fetched in the background, and a field is only
overwritten when you say so.

**Classifications are kept whole**: the scheme, the number and the caption a
catalogue gave it (`DDC`, `004`; `GND`, `4203576-4`, `Schatz`). The number is
what a tag suggestion is matched on, so a German record and an English one
suggest the same tag. It is offered on the add form with the suggestions ticked,
so it is a proposal you confirm rather than a tag applied behind you.

Four schemes are stored: Dewey and Library of Congress shelf numbers, the
subject headings the German National Library assigns, each with the identifier
that names it in the national authority file, and Library of Congress Subject
Headings, which the record supplies as a phrase rather than a number. A book shows
the headings it carries and any of them can be filtered on. Each scheme also names a
**filing rule**, which is how its call numbers sort: a Dewey number files as its own
text, a Library of Congress one files by class letters then class number, so that
`BF75` stands before `BF575` as it does on a shelf, and a scheme with no rule of its
own files as text and offers no shelf order at all. A shelf can be ordered by either
of the two schemes that place a book on one.

**A provider list.** Every catalogue this build can ask is listed in Settings, with a
switch and a position. Off means not asked, not deprioritised. The order is the order they
are asked in; which source is believed when two disagree is a separate rule that is
deliberately not exposed.

**Which catalogues, and in what order by default.** For a scanned or typed ISBN, the German
National Library and K10plus are asked together and their records merged. When neither
answers, the rest are asked in turn until one does: the National Library of Greece, the
Polish National Library, the Royal Danish Library, the Italian National Library Service
(SBN, Italy's union catalogue), PORBASE (Portugal's), the National Széchényi Library
(Hungary's), the Slovak National Library, Open Library, the Austrian National Library, the Czech National
Library, the Spanish National Library, LIBRIS (the Swedish union catalogue), Melinda
(the Finnish union catalogue), BIBSYS (the Norwegian union catalogue), the Argentine National Library, the Uruguayan National Library and Google Books. The Greek, Polish, Danish, Italian, Portuguese, Hungarian, Slovak, Austrian and Uruguayan libraries are
asked only about ISBNs in the registration
groups they collect, so a German book does not wait on Athens, and Settings names the groups
beside each. A title search asks the German National Library, K10plus, Open Library, the
Greek and Austrian libraries and Google Books at once, and also the National Library of
France and the Library of Congress, which answer title searches and no ISBN lookup.

**Google Books needs a login the library supplies; the national libraries that need one come
with it.** Google Books takes an API key, and is asked after the free catalogues because
Google may charge for a request. The Argentine and Uruguayan national libraries each take a username and
password that the library itself publishes for anyone to use; Endpaper carries those
published pairs, so only Google Books needs anything typed. A library with its own account at
either enters it under Settings, and that is used instead. Where the logins are stored and how
they are protected is in [the configuration reference](configuration.md#catalogue-logins).

---

**Covers are stored here**, not hotlinked. Every candidate image is fetched and
checked before it is offered, so a broken link never becomes a book's cover, and
a stored cover survives the source going away. Fetching is restricted to an
allowlist of hosts.

**More than one image of a book.** Beside the cover the shelf shows, a book keeps up
to seven more: the back, the spine, a dust jacket variant, as evidence of which edition
you hold. Any of them can be made the shelf cover, and the one it replaces is kept in
its place.

## Bringing a library in

**From the files themselves.** Point the add page at book files, or at a whole
folder, and Endpaper drafts rows out of what the files say. EPUB 2 and EPUB 3,
MOBI, AZW and AZW3, FictionBook as both `.fb2` and `.fb2.zip`, CBZ, and PDF.
Title, authors, series and the position in it, publisher, year, language and
description, as far as each format carries them. **The files are read in your
own browser and are never uploaded**: only what a file said is sent, plus, for a
file picked from a folder, its location and a fingerprint computed from up to 12 KiB
of its bytes, which everyone who can see the book can see. The app never takes
custody of a member's book file. What holds that up is the server rather than the
page: no route accepts a book file, so there is nowhere to send one. The one file a
server may read is one an operator put in the lending store of a library, mounted read only
(`LENDING_STORE_DIR`), and it keeps no copy of that either. A file that
will not open stays in the queue with
its name and the reason rather than failing the batch, and a format Endpaper
does not read is counted and reported rather than passed over in silence.

**CBR is the one refusal, and it is a licence rather than a gap.** A CBR is a
RAR archive, and the standard decoder's licence forbids using it to recreate RAR
compression, which is not something a published image can carry. A CBR named in
an export, or attached to a book in an imported Calibre library, still files as
a comic.

**A folder of chapter files is one audiobook**, not thirty books. M4B and tagged
MP3 are grouped before anything is queued: files naming an album belong to that
album on the folder they share, files naming none belong to their own folder,
and an M4B naming none is a book on its own. The queue says how many files each
candidate was made of, lists them, and offers to file them separately.

**A file whose own metadata says nothing is offered a catalogue lookup**, under
its own name and the folders above it. Offered rather than automatic, and paced,
so a folder of three hundred does not spend a morning's search budget in a
minute. **A file that states its ISBN is offered the lookup a scanned barcode
gets**, through the same paced press: the catalogue's record wins, and the
file's own fields fill only what the record leaves blank. A record whose title
shares no significant word with the file's is shown rather than taken, and the member
chooses between the two.

**From another app's export**: Goodreads, LibraryThing, StoryGraph, Libib and
Openreads. **This file is uploaded and read on the server**, unlike the book
files above, and so is a MARCXML file. The columns are worked out from the
header row and shown before anything is saved, the preview names which reader
ran and how many rows the file marks as deleted, and a title your old app says
you deleted is not brought back.
Where a service needs one, there is a reader per service: LibraryThing packs a
publisher, a year and a format into one cell, and Openreads packs a book's
starts and finishes into another.

**From a Calibre library's own index.** Choose a copy of `metadata.db` and every
book in it is read in your own browser, with the ISBN, the series and the
position in it, the publisher, the language, the description and whether the
book has a file. The library folder is an optional second pick: the
`metadata.opf` beside each book fills in what the index left empty, where the
two disagree the index is kept, and the count is shown before anything is
written rather than left for you to find. Each book file the index lists is
recorded on its book, its location and a fingerprint as for a file picked from a
folder, and a book whose file is already in your library is recognised rather
than added twice. A folder holding `metadata.db` at its top, picked on the add
page, is read through the index the same way: one row for each book, carrying
every one of its files. Nothing is written until the counts have been shown, and nothing is
ever written back to the library. **Copy the file first and import the copy**: a
Calibre library has exactly one writer, and the card says so where you are
standing.

**From a household's own OPDS server**: Calibre-Web, Komga, Kavita, Ubooquity
and anything else serving an OPDS 1.x Atom catalogue. An admin adds the feed
address and, where it needs one, a login sealed with the same key every other
stored credential uses; any member can then sync it, and what the feed lists
arrives as books they own. **The app has no screen for this**: the feed is added and synced
through Endpaper's API. **Titles and authors**, measured across seven
self hosted servers: not one emits an identifier, so what a book is still comes
from the catalogue chain. Matching is by ISBN where the feed carries one and by
title otherwise, a sync fills gaps and never overwrites what somebody wrote, and
only an entry saying the member holds the book is taken, because a title a
server offers to lend is not a holding.

A feed is fetched by the server rather than by your browser, and the reason is
that a feed is a catalogue rather than a file: there is nothing to avoid
storing, and a browser cannot fetch a self hosted server that sends no
permissive CORS headers. **No route accepts a book file.**

**Import and export** as CSV, export as plain text or as one web page that opens
offline, and a full backup and restore.

## Finding things

**Search** across title, author, ISBN and contents note, with filters for tags, collection,
series, shelf location, format, reading status and ownership. A filter set can
be saved as a view.

**Card, list or table.** The list is one dense row per book: a tiny cover, the
title, and the author, series, year and reading status beside it, plus a marker
where the book is out on loan or nobody has confirmed the library holds it. The
table carries the metadata columns, sorts on what the server can genuinely
order by, and draws whichever of them you pick. Both the view and the columns
are remembered in the browser, and both are remembered per mode: a library
opens on the dense list and a household opens on the cards, and neither
overwrites what the other chose.

**Series** and **author** pages group the shelf by what it already knows, and a
series page works out which volumes are missing rather than making you notice.

**A saved view** keeps a filter combination under a name, including a wishlist:
books you want but do not own, which is the same data as ownership rather than a
second list to maintain.
Authors can be **merged** when one person arrives spelled several ways: the merge
records a decision and never rewrites a book, so it is reversible and survives a
re-import.

**Duplicates** finds books that look like the same title, matched on normalised
title and author rather than ISBN, so different printings are caught.

## Reading and lending

**Reading status**: unread, want to read, reading, read, and did not finish, per
person rather than per book.

**Reading progress** records the page you reached, or a percentage for an
audiobook, as many times as you like. Recording progress on a book you had
abandoned returns it to reading; nothing deletes the log.

**KOReader progress sync**: point KOReader's progress sync at your library with a
password made for it on your account page, and your devices keep each other's place
while the book's reading log fills itself in, a row a day as you move, with the book
marked read when you reach the end. A file whose fingerprint was taken when you added it
is matched to its book by itself; any other waits for you to link it once.

**Readwise highlights**: save your Readwise token on your account page and your
highlights arrive once a day, private, on the book they belong to, with deletions
following. A Readwise book that matches no book in the library, or more than one, is
listed for you rather than guessed. Nothing from your library is sent to Readwise: only your token and Readwise's own references.

**Notes** and **quotes** hang off a book. A quote is verbatim text with an
optional page and your own remark beside it, kept separate so one is not
mistaken for the other.

**Loans** record who has a book and when it is due, including people who are not
members. Overdue loans are chased on a schedule you set, and the digest goes out
on every channel switched on: **in the app**, **email** over SMTP, a **Telegram**
chat, and a **webhook** of your choosing. The three that send outward land in a
mailbox or a chat, so private books are left out of all of them and reported
only as a count. The in app notice is the one with a reader, so it carries what
that reader may already see, their own private books included; it is also the
only one that needs nothing set up, and it is on to begin with.

**Overdue loans have a page of their own**, with the reminder channels' standing
state beside them. The library page says how many and links to it; the loans
page keeps every loan in one list and marks the late ones in place. What the
channel lines can say is bounded, and the page says so: the app records what
each channel did on its last run, not which reminder reached which borrower.

**Every loan says how long the book has been out**, in whole days, and a late
one says how far past its date it is beside the date itself. Both are computed
on the server, in the same place the reminders read, so a row and a reminder
cannot disagree about the same loan.

**In library mode every member chases every loan**, not only the ones they lent
or borrowed, because a volunteer at an archive is not an admin and still has to
chase a book somebody else lent out. Private books stay out of it in every mode:
the relaxation is about who is party to a loan, not about which books exist.

**A reminder channel that has stopped working says so**, under the switch that
configures it, on the overdue page beside the loans, and, once it has been
failing for a day, on the library page. A setting the app will not use is
reported at once, because nothing was tried; a destination that could not be
reached only after it has failed repeatedly, so a network blip does not raise an
alarm.

**A queue for a title whose copies are all out**, in library mode: a patron is
placed in it at the desk, the desk reads it first in line first and can end a
place, and placing one while a copy is in puts that copy aside at once
instead. A member reads the queue by surname, given names and the card's last four
digits; an admin reads the whole card. **The app has no screen for this**: the desk reaches
it through the API.

**Willingness to lend** is a property of a book, so somebody can see what you
would part with before asking.

## Organising

**Tags**, with a predefined set seeded on first run.

**Collections**: named parts of a shelf, one per book. Filing changes nothing
about who may see a book.

**Multiple copies** of one title, each with its own condition, location and
lending state. Copies share their book's ISBN; a second book of one ISBN is
refused when it is added.

**Ownership** distinguishes what the library holds from what it wants.

**Bulk edits** tag, re-shelve, set a status or delete a whole selection at once,
so a shelf reorganised in life does not take an evening to reorganise here.

**Spine and item labels** print onto a sheet of labels as a PDF, for a selection on the
library page or for one copy on its book's page. A spine label carries the call number in
the chosen classification and, if wanted, an author mark; an item label carries the copy's
accession number as a barcode, with its call number and shelf location if wanted. Before
printing, the dialog counts the labels and sheets, starts on any label of a part used sheet,
and lists each copy that gets no label with its reason; copies without an accession number
can be numbered from there. Every copy you own is numbered when it is added, and library
mode shows the number large on its page, to pencil inside the cover until a label is printed. A copy that already carries a number of its own, stamped or written in before the app, keeps it: recorded on the copy, the desk, maintenance and a stocktake find the copy by scanning or typing either number. The PDF is saved as a download, to open and print from the
computer's own PDF viewer.
Once the PDF is saved, the dialog lists its labels, all ticked, for the member to untick any
that jammed and mark the rest as printed. The library filter "No spine label yet" or "No item
label yet" then finds what still needs one.

**Library cards** print the same way, from the patron register: for one patron, for every
patron ticked across several searches, or straight after registering one. A card carries the
library's name, the patron's name and the card number as a barcode with its digits beneath,
and nothing else about the person; the registration's end date is a setting, off by default.
A patron registered without a number is issued one. "Replace lost card" asks first, issues a
new number, makes the old one answer "replaced" at the desk for good, and offers to print the
new card. Cards print on a sticker sheet or a plain sheet with crop marks, in library mode.

**Custom fields**: a fact the library keeps about a book that Endpaper has no
column for, defined once and filled in per book. A field can be declared to hold
a web link, and then renders as one, which is what makes a book's page in a
calibre-web instance one tap away. Renaming a field keeps every value under it;
deleting one takes them all, and is admin only.

## People and privacy

**One account per person**, and the first account created becomes the admin,
whichever way you sign in. Authentication is local, LDAP, or a reverse proxy that
has already authenticated the reader.

**A private book is visible only to the member who added it.** This is enforced
in one place and asserted by a test that walks every backend module: an
unfiltered query fails the build rather than leaking quietly. An invisible book
answers 404, never 403, because a 403 confirms the id exists.

**Trash** holds a deleted book until it is purged, so a mistake is recoverable.

## Knowing what you have

**Statistics**: what is on the shelf, who reads what, what got finished when, and
how the year compares to the last. Every count obeys the privacy rule, so a
library wide total is not a way to learn what somebody keeps private.

## Running it

**One container**, a single SQLite file and a directory of covers. `GET
/api/healthz` answers container probes and genuinely touches storage, so a pod
whose volume vanished reports unhealthy rather than staying green.

## The interface

Palettes ported from editor themes and drawn from the materials of the book, each light
and dark, decorated papers, and a per account choice.
English and German throughout, the seeded tag vocabulary included: a predefined
tag reads in the language you chose, while a tag you invented or renamed is
shown exactly as you typed it. The German is written so that the app
addresses the reader in neither `du` nor `Sie`, so the same catalogue reads
correctly in a household and in a library without either being told which it
is. One button says "Überrasch mich", which is the reader addressing the app
and not the other way round. Installable as a PWA. Keyboard reachable, and
tested for it.

The book page folds into sections whose defaults follow the book: a loan section
opens on a book that is out, copies on a book with more than one, and your own
choice to open or close one is remembered.

**Settings is an index of eight screens**, each with a sentence saying what is
behind it: appearance, your account, catalogue sources, your library, the public
catalogue, lending, data and accounts, and about. Nothing there folds. Every screen has its own address, so a
setting can be linked to rather than described as "third card down".

**An email address per member**, optional, set while an account is being created
or afterwards on the account screen. Whoever creates the account can give one:
the person registering, or the admin creating a test account. A
member with none is told so rather than shown an empty box, and a member whose
account came from a directory that supplies no address is told that the field is
theirs to fill in. **Nothing is sent to it yet**: overdue reminders go to the
household mailbox, and the address is there so that they can stop having to.

**An About screen** names the version it is running, links the source, and asks
once, in one sentence, whether you want to buy the author a coffee. Nothing else
in the app asks at all.

**MARC21 import and export** (library mode). Read a MARCXML file another
library exported; write the whole shelf back out as MARCXML. Matched on ISBN,
then author and title together. Carries the classifications, which is what a
receiving library shelves by, and names in `040 $a` the national library that
created a record where it has a citable MARC organization code. The export writes one record
per title rather than per copy, and each copy you can see is a holding in it: its shelf in
`852 $c`, its id and its label in `876`, and in `876 $x` the number the copy carried before the app.

**ISO 2709 (`.mrc`) is read and deliberately not written**, the binary MARC serialisation a
library system's export usually is. Each record is checked against the MARC 21 structure and
converted to MARCXML, so one damaged record is skipped and counted rather than failing the
file. The character set is read from the record's leader, and the import can be told which
set to read instead, for an export whose leader says the wrong thing. Writing it is refused
because it carries a directory of byte offsets that has to agree with the field data after
every change, and every consumer that reads it reads MARCXML too. Authority record
import is also out: this app stores an author identifier, not an authority
record.

**A public catalogue, off by default and behind two switches.** Library mode
changes what a cataloguer sees: call number, Classification and the record
source in, ownership, lending willingness and reading status out. It also opens on the dense list,
which is the view that puts the most records on a counter's screen. Which
columns the table draws is chosen from that set, and both the columns and the
view are remembered separately for each mode, so turning the mode on and off
does not rearrange a household's catalogue or move it off the view it chose.
The call number is Dewey and Library of Congress, the two schemes that place a
book on a shelf, and it sorts by neither the text in the cell nor by one
scheme's rule applied to both: each scheme declares how its own numbers file,
and pressing the header cycles the shelf orders and names the one it is
reading. It publishes nothing. The publish switch is a second, separate
decision, and a library running library mode internally without publishing is
the common case rather than an edge one. Publishing is refused by the server
whenever library mode is off, so turning library mode back off cannot leave a
catalogue public.

What a reader with no account gets is **search and one item record, and nothing
else**, unless an admin turns on a switch of its own, off by default, that adds
one thing to the record: whether the book is **on the shelf or on loan**. A
title with several copies reads as on the shelf while any public copy is in. A
stranger sees whether it is out now, and somebody who keeps checking can tell
when that changes; nobody sees when it is due back or who has it, and a
private copy counts for nothing either way. The record names its source, the catalogue it came from or how it was
entered; whether it was changed here is not published. Ownership, lending
willingness, reading status, member names, notes, purchase details, the trash
and every per member field are absent from the payload, not merely hidden by a
client. **Private books stay private in every mode**: that rule is not the
switch's to relax. The public routes are rate limited, and a published
catalogue is `noindex` until indexing is separately allowed, because
publishing a catalogue and inviting a search engine to crawl it are different
decisions.

**An SRU server, on the same two switches and one of its own.** A published catalogue can be
searched by a person; being searched by another institution's software needs a
protocol, and the one this domain uses is SRU. `/sru` takes a CQL query and
answers MARCXML, and `operation=explain` tells a client which indexes exist
without anybody having to ask a human. It exposes **exactly** what the public
catalogue exposes and not one row more: the same gate, the same rows, the same
rate limit, and records built by the same MARC writer the export uses. A hostile
query is bounded five ways on the parse and once more on what it costs to run,
and refused as an SRU diagnostic rather than as an error a client cannot read.
Publishing the catalogue and serving it over SRU are separate decisions, so the
protocol has its own switch, off on a new installation until an admin turns it on, and
on after an upgrade where the catalogue was already published. With library mode,
publishing or that switch off, the endpoint does not exist.

**An OAI-PMH provider, on the same two switches and one of its own.** Searching is one
question another institution asks; collecting is the other, and union catalogues and
aggregators collect over OAI-PMH. `/oai` answers the six verbs with Dublin Core or MARCXML,
pages a harvest with a resumption token, and stamps every record with the day it last changed,
so an aggregator coming back asks only for what is new. A record that leaves the published
catalogue, by the trash, by being made private, by a merge or by a restore, answers as
deleted from then on, so an aggregator learns to drop it. It serves the same records the
public catalogue does, through the same gate, the same rows and the same rate limit, with
Dublin Core built from the same public record the JSON catalogue sends, **plus** the day each
record last changed and which records have left. A record never edited carries the day its
book was added, which the JSON catalogue does not show. Its switch is off on every
installation, new or upgraded, until an admin gives a repository contact address and turns
it on. With library mode, publishing or that switch off, the endpoint does not exist.

## Deliberately not built

**No offline mode.** Everything on every screen comes from the API, so an
offline shell could only lie.

**No Apple build, and none planned.** No iOS app, no iPad app, no macOS
desktop client. The reason is hardware rather than product: building for an
Apple platform requires Apple hardware to build on. On those platforms the
progressive web app is the whole offering, and it is a real one, with its own
icon and its own window. It needs the deployment reachable, like every other
screen here.

**No social features**, no federation, no recommendations, no reading goals.

**No Z39.50 server.** SRU is served and this is not: Z39.50 is a binary
protocol over raw TCP, normally served through YAZ, and is not a shape this
stack takes.

**No author biographies or portraits.** The shelf stores a name and, where a
catalogue asserted one or somebody confirmed one, that spelling's number in an
authority file. Confirming a GND number keeps the ISNI, Library of Congress
number, VIAF cluster and ORCID iD the same record carries, each only where it
carries exactly one, the Wikidata item where the record links at most one and
Wikidata names no other for that GND number, **and the
national library numbers for Brazil, Argentina, Spain, Portugal, Italy and
Chile**, which the GND record does not carry and the VIAF cluster it names does.
That is what lets an author be looked up outside German. Dates and a one line
description are shown while you tell two same named writers apart, and are not
kept. In library mode, a name neither the GND nor the Library of Congress holds
is also put to ORCID, which registers researchers; a household is not offered
its answers to a name, because for the authors of a household shelf they are
mostly other people with the same name. An author stays a derived fact rather
than a second thing to maintain.

**Portugal's is checked and resolved.** Confirming a GND number asks the
Biblioteca Nacional de Portugal's authority file for the Portuguese number the
VIAF cluster names, and keeps it only where that record gives the person one
of the names the GND record does, or links that same cluster; where the
library cannot be reached, the number is kept as the cluster names it. An author whose only number is a
Portuguese one is looked up in that file by the number, over plain HTTPS.
**The other five are stored and not resolved**,
because none of them serves its authority file to a number lookup this app
could make: Spain's open SRU serves book records only and its Z39.50 refuses
without a login; Italy's union catalogue serves no authority database
over Z39.50 and no SRU; Argentina's authority file answers Z39.50 with the
published login but no index takes the number, only a name; Brazil's
catalogue refuses every request; and Chile's accepts no connection, and VIAF
writes its numbers in a longer form than Wikidata records for it. The
identifier arrives free with a confirmation, which is what would make an
adapter for one of them cheap on the day it becomes possible.
