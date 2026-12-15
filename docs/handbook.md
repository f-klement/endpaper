# The Endpaper handbook

How to use Endpaper, by task, in the order a new member meets it. The first part is for every
member; the second is for whoever administers the library.

This handbook teaches tasks. Whether Endpaper does something at all, and what it deliberately
does not do, is [the feature list](featurelist.md). Installing it, environment variables and
everything else an operator sets outside the app is [the configuration reference](configuration.md).
The words it uses (member, book, copy, loan, private book) mean what [the glossary](../GLOSSARY.md)
says they mean.

Labels in this handbook are the ones the English interface shows. The interface also speaks
German; this handbook is English only.

## Contents

**For members**

- [Signing in](#signing-in)
- [Installing on a phone](#installing-on-a-phone)
- [Adding a book](#adding-a-book)
- [Bringing a library in](#bringing-a-library-in)
- [Private and shared books](#private-and-shared-books)
- [Reading](#reading)
- [Lending and overdue loans](#lending-and-overdue-loans)
- [Finding books](#finding-books)
- [Trash and undo](#trash-and-undo)
- [Appearance](#appearance)
- [Reading the shelf from an ebook reader](#reading-the-shelf-from-an-ebook-reader)

**For admins**

- [The first admin and accounts](#the-first-admin-and-accounts)
- [Confirming new accounts](#confirming-new-accounts)
- [Catalogue sources and logins](#catalogue-sources-and-logins)
- [Reminder channels](#reminder-channels)
- [Library mode and the public catalogue](#library-mode-and-the-public-catalogue)
- [A Lectern for visitors](#a-lectern-for-visitors)
- [SRU and Z39.50 for other libraries](#sru-and-z3950-for-other-libraries)
- [OpenURL and link resolvers](#openurl-and-link-resolvers)
- [Seeing the library as a member](#seeing-the-library-as-a-member)
- [Backup and restore in the app](#backup-and-restore-in-the-app)
- [Folding author spellings and duplicates](#folding-author-spellings-and-duplicates)

## For members

### Signing in

How you sign in depends on how the library was set up, and the operator chose that when
installing it ([sign-in modes](configuration.md#sign-in-modes)).

| The library signs you in with | What you do |
|---|---|
| Its own accounts | Sign in with a username and password. **Create Account** on the same screen makes one, if the library allows new accounts. |
| A directory (LDAP) | Sign in with your directory account. Your password is managed there, not in Endpaper. |
| A sign-in portal in front of it | Nothing: the portal signs you in, and Endpaper shows no login screen at all. |

**The first account created becomes the admin**, whichever way the library signs people in.

**Forgotten your password?** on the login screen asks an admin to let you back in. The admin
approves the request and reads you a one time code; you type it with a new password under
**Get back in**. Nobody can start a reset for you: only you can ask. This is offered only where
the library keeps its own accounts, since a directory or a portal owns the password otherwise.

If the library confirms new accounts, registering asks for an email address and sends a code to
it. Type it under **I have a confirmation code**, or ask an admin to confirm the account for you
([Confirming new accounts](#confirming-new-accounts)).

Your top bar menu, under your name, holds **Switch Account** and **Logout**. Behind a sign-in
portal neither is shown, because the portal owns your session.

**Settings, Your account** shows your email address, which is optional. No reminder is sent
to it: reminder mail goes to the addresses under **Send reminders to**. Below it is the history
of your account: who approved a password reset and how your address was confirmed. A KOReader
device and a reading app sign in with a separate password made on the same screen
([Reading the shelf from an ebook reader](#reading-the-shelf-from-an-ebook-reader)).

### Installing on a phone

Endpaper is a progressive web app. Open it in your phone's browser and choose **Add to Home
Screen** (the browser's own menu names it), and it gets its own icon and its own window. There
is no app store and nothing to sign.

It is still the web interface talking to your library, so it needs the library reachable from
where you are. There is no offline mode. On iPhone, iPad and Mac this is the only way to install
Endpaper: there is no Apple build ([the feature list](featurelist.md#deliberately-not-built)
says why).

**Scanning a barcode needs the camera, and a phone browser gives a page the camera only over
HTTPS.** If the Scan page says **Camera unavailable**, ask whoever runs the library; it is the
first item under [before you expose it](configuration.md#before-you-expose-it).

### Adding a book

Everything here starts on **Scan** in the top bar.

**Scan a barcode.** Press **Start scanning** and point the camera at the barcode above the ISBN.
The camera stays closed until you press it, and **Camera light** turns on the torch. If nothing
reads, hold the book further back so the camera can focus. Endpaper looks the ISBN up in the
library's catalogues and shows the record before saving anything.

**Type the ISBN** under **Or enter ISBN manually** and press **Look up**, when the barcode is
damaged or there is no camera.

**Search by title or author** under **Or search by title**, for a book whose ISBN you do not
have. Pick a result to fill in the details; nothing is saved until you confirm. Some catalogues
are too slow for a quick search, and **Search harder** asks them too.

**By hand.** When no catalogue knows the book, **Add it by hand** opens a form that needs only a
title.

Before saving, the confirm card shows the record with what you can set for this copy: tags,
collection, ownership, where it is shelved, format, condition, and where and when you bought
it. **Private (only visible to me)** keeps the book to yourself
([Private and shared books](#private-and-shared-books)). **Add to Library** saves it.

Endpaper starts the next book's shelf, collection, ownership, condition and purchase details
from the last book you added, under **Carried over from the last book**, so a whole shelf is
typed once. Change or
clear any of them for the book in hand. If the last book was private, the next one starts
private too, and the card says so.

**A second copy.** Scanning a book the library already holds says **This book is already in the
library: same ISBN**, and offers **Open the copy already in the library** or **Add another
copy**. A copy is a separate object with its own shelf, condition and loan; it takes its tags,
cover and privacy from the book already there. On a book's page, **Your copies** lists every
copy and has the same **Add another copy** button.

**Rapid intake.** **Scan several** keeps the camera running: each barcode is looked up and
queued without stopping. **Finish scanning** ends the run, and **Add all** saves the batch once
you have reviewed it. A misread barcode is caught in the queue rather than becoming a book.
**Shelf for everything in this run** sets one location for the whole batch.

After saving, a book's page holds everything else. **Find more details** asks the catalogues
for fields the book is missing and fills only empty ones; **Refresh Metadata** in the header
asks again for the whole record. **Upload Cover** replaces the cover with a photo. The page
edits what the library says about its copy (shelf, series, tags, collection, copy details,
custom fields) and offers no form for the title or the author, which come from the record.

### Bringing a library in

Most of these are on **Settings, Your library**. Choosing files from a folder is on **Scan**.

**From the book files themselves.** Under **Add from a file** on the Scan page, pick book files
or **A whole folder of books**. Endpaper reads what each file says about itself (title, authors,
series, publisher, year, language) and queues one row per book, which you review and save with
**Add all**. **The files are read in your browser and are never uploaded.** Only what a file
said reaches the library. For a file picked from a folder, so is its name, the folders above it
and a fingerprint computed from up to 12 KiB of it; everyone who can see the book can see those.
The formats read are listed in [the feature list](featurelist.md#bringing-a-library-in).

- A folder of audiobook chapter files becomes one audiobook, not one book per chapter. The row
  says how many files it was made of, and **Add them as separate books instead** undoes that.
- A file whose metadata says nothing useful is offered a catalogue lookup under its own name. The
  button counts the rows waiting for one, as in **Look up 3 in the catalogues**. It is paced so
  one large folder does not use up the catalogues' allowance, and it sends the file names, never the files.
- A file that states its ISBN is offered the same lookup a scanned barcode gets. Where the
  catalogue's record names a different title, both are shown and you choose.
- Picking the same folder again checks which saved files are still there and lists the ones not
  found, which **Mark these as missing** marks on their books. Nothing is removed.

**From a Calibre library.** Calibre keeps its index in `metadata.db` at the top of the library
folder. **Copy that file first and choose the copy** under **Bring a Calibre library across**: a
Calibre library has one writer, and reading the live file while Calibre writes to it gives a
half written copy. Endpaper reads the copy in your browser and shows the counts before writing
anything. **Pick the library folder** as well, and the `metadata.opf` beside each book fills in
what the index left empty, and each book's files are recorded on it as above. Picking a folder
with `metadata.db` at its top on the Scan page reads it through the index the same way.

**From another app's export.** **Bring a library across** takes a CSV or TSV export from
Goodreads, LibraryThing, StoryGraph, Libib, Openreads or anything with a title column. Unlike a
book file, this file is uploaded and read on the server. A review in the export arrives as
a private note unless you already have a note on that book
([Private and shared books](#private-and-shared-books)). The columns are worked out and shown
before anything is saved, rows the old app marks as deleted are left out, and **Add books that
are not in the catalogue yet** decides whether unmatched rows become new books.

**From a device or a store.** **Bring a library across from a device or a store** reads the
library file of Kobo, Google Play Books (a Takeout archive), Apple Books, Kindle for PC, Adobe
Digital Editions and Moon+ Reader. Each card says which file to pick and where the app keeps
it. The file stays in your browser. A store often knows only a title and its own identifier, so
books from Google Play Books arrive without an ISBN; **Look up books by their store id** under
**Books from a store** fills them in afterwards.

**KOReader highlights.** **KOReader highlights** takes the metadata files KOReader keeps beside
each book (such as `metadata.epub.lua` in the book's `.sdr` folder) and matches each to the book
holding the same file. Highlights arrive private
([Private and shared books](#private-and-shared-books)).

**MARC records** from another library (**Take a catalogue across**) are offered in library mode
only ([Library mode and the public catalogue](#library-mode-and-the-public-catalogue)).

**Covers.** Covers are downloaded and kept by the library. Books that arrived through an import
have none yet; **Fetch missing covers** finds them.

A self hosted OPDS server (Calibre-Web, Komga, Kavita and the like) can be synced into the
library as well: an admin adds the feed once and any member syncs it. The app has no screen for
this: it is reachable only through Endpaper's API.

Any import that finds a book already on the shelf matches it rather than adding it twice, and
one that finds a book only in the trash says so rather than adding a second.

### Private and shared books

**Every book is shared with the other members unless you make it private.** A shared book's
existence, who has it and whether it is lent out are visible to everybody in the library.

**Private (only visible to me)**, on the confirm card or at the top of a book's page, makes a
book yours alone in the app: no other member sees it in the library, in search, in the stats,
or by guessing its address. Only the member who added a book can change its privacy. Filing a
book in a collection changes nothing about who sees it.

A private book stays private in every mode, library mode and the public catalogue included, and
overdue reminders sent by email, Telegram or webhook leave it out.

A note written on a book's page is visible to every member who can see the book, and cannot be
made private afterwards. A review brought in with another app's export arrives as a private
note, marked **Only visible to me**, unless you already have a note on that book. Quotes are
visible to every member who can see the book. Highlights arrive private and are shared one at a
time with **Share**.

**Private means private in the app.** Everything this section and [Reading](#reading) call
private or yours alone is in an admin's backup
([Backup and restore in the app](#backup-and-restore-in-the-app)) and in the database whoever
runs the server keeps.

### Reading

Your status, rating, dates and progress are yours alone in the app
([Private and shared books](#private-and-shared-books)): two members reading the same copy do
not overwrite each other. They are in the **Your reading** section of a book's page.

| What | How |
|---|---|
| Status | **Unread**, **Want to Read**, **Reading**, **Read** or **Did not finish**. A book you gave up on keeps the date you started it and never counts as finished. |
| Rating | One to five stars, cleared with **Clear rating**. |
| Dates | Set by the status: **Reading** records the day you started and **Read** the day you finished, shown as **Started** and **Finished**. |
| Progress | **Record progress** logs a page reached or a percentage, with the minutes read if you like. Recording progress on a book you had abandoned returns it to Reading. |
| Talking about it | **I would like to talk about this book, ask me about it** tells the others; the book then shows **Talk about it**. |

**Notes and quotes** has three lists. A note is free text. A quote is a passage copied out, with
the page it is on and a line about why (**Add quote**); every quote the library can see is on
**Quotes** in the menu, newest first. Highlights come from a reading device: from KOReader
([Bringing a library in](#bringing-a-library-in)), or from Readwise once a day if you save your
Readwise access token under **Settings, Your account, Readwise highlights**. Nothing from the
library is sent to Readwise.

To keep your place across KOReader devices and have your progress fill itself in, see
[Reading the shelf from an ebook reader](#reading-the-shelf-from-an-ebook-reader).

### Lending and overdue loans

On a book's page, **Lending this copy** records a loan. Under **Who is borrowing it**, choose
**A member**, or **Someone else** and type their name: the borrower needs no account. Set **Due
back** if you like, press **Loan**, and **Mark as Returned** when it comes back.

**Lending** on the same section says whether you would part with the book: **Happy to lend**,
**Using it myself right now** or **Never lent**. Lending a book marked never lent asks first, and
so does lending a copy filed in a collection the library keeps as not for loan. A copy filed in
a reading room collection has no **Due back** to set: it is lent for the day and due back at
closing, and its loan reads **Reading room** wherever loans are listed.

A file the library lends is borrowed from a reading app
([Reading the shelf from an ebook reader](#reading-the-shelf-from-an-ebook-reader)). Otherwise a
digital copy is not lent: **Request access** asks its holder, who answers with
**Grant** or **Decline** and hands the file over outside the app.

**Loans** in the top bar lists every loan on a book you can see, with how long each book has been out and how far a
late one is past its date. **Active only** and **Overdue only** narrow it.

**Overdue** loans have a page of their own, linked from the library page when any are late.
Each member sees the overdue loans they lent or borrowed, their own private books included; in
library mode, and for an admin, it shows every overdue loan on a book they can see, since a
volunteer still has to chase a book somebody else lent out. The page also says whether each reminder channel is working
([Reminder channels](#reminder-channels)).

### Finding books

**Library** in the top bar is the whole shelf.

- **Search books** looks in the title, the author and the ISBN.
- The filters narrow by tag, collection, series, author, where a book is shelved, format,
  reading status, ownership, willingness to lend and classification. **Save this view** keeps a
  combination under a name. **Wishlist** in the menu is one such view, ready made: books you
  want to read and do not own.
- **Covers**, **List** and **Table** are three ways to show the same shelf. **Columns** picks
  what the table shows. Your choice is remembered in this browser.
- **Select** turns on selection, for tagging, re-shelving, setting a status, filing in a
  collection or deleting many books at once (**More actions**).

The menu holds the other ways in:

| Page | What it shows |
|---|---|
| **Series** | Every series, with the volumes missing from it. |
| **Authors** | Everybody the shelf credits, each linking to their books ([Folding author spellings and duplicates](#folding-author-spellings-and-duplicates)). |
| **Collections** | Named parts of the shelf, such as physical against ebook. A book is in one collection or none; use tags for the rest. An admin can press **Mark not for loan** on a collection: lending a copy filed in it then asks first, and a scanning station refuses it. **Lend in the reading room only** lends every copy filed in it for the day, never renewed; a hold or a request is offered such a copy only when no other copy is in. **Lend as usual** undoes either mark. |
| **Quotes** | Every quote the library can see. |
| **Stats** | What is on the shelf, who added it, what got finished when and the pages read. Every count leaves out what you cannot see. |

**Tags** are shared by every member. A set is built in; **Add a tag** on a book creates a new
one, which then belongs to everybody. Deleting a tag is for an admin, and takes it off every
book.

**Custom fields** hold a fact the library keeps that Endpaper has no column for, such as a
link to the same book in another app. They are defined under **Settings, Your library, Custom
fields** and filled in on a book's page with **Edit details**. A field declared as **A web
link** opens as one. Deleting a field is for an admin, and takes its value off every book.

**Export Library** in the menu writes the shelf out as a spreadsheet, plain text or a web page
that opens without a connection.

### Trash and undo

**Move to Trash** at the bottom of a book's page deletes it, and the message that follows
offers **Undo**. Deleting a selection moves every book in it to the trash too, and offers
**Open trash**.

**Trash** in the menu holds deleted books, with everything on them, until somebody empties it.
Nothing is removed on its own. **Put back** returns a book to the shelf. **Delete for good**
cannot be undone, and only the member who added a book can do it; a book nobody is recorded as
adding is an admin's to delete. **Empty the trash** deletes for good every book you added and, for an admin, those nobody
added.

A book in the trash still holds its ISBN. Scanning or importing it again says so instead of
adding a second; put it back, or have it deleted for good first.

### Appearance

**Settings, Appearance** holds the language the app speaks on this device, and **Choose a
palette, light or dark, and a wallpaper**, which opens a preview of your own library. **Follow
system** matches your phone or computer. **Surprise me** picks a different wallpaper each
visit. The palette, mode and wallpaper are saved to your account, so they follow you to another
device; the wallpaper is switched off when your system asks for more contrast.

### Reading the shelf from an ebook reader

Two things connect a reader: KOReader's progress sync, and in library mode a catalogue a reading
app borrows files from. Both sign in with the same sync password.

1. Under **Settings, Your account, KOReader sync**, press **Make a sync password**. Copy it: it
   is shown only once.
2. In KOReader, open **Progress sync**, choose a custom sync server, and log in with the
   **Server**, **Username** and **Password** the account page shows.

Your devices then keep each other's place, and the book's reading log fills itself in, one row
a day, with the book marked read when you reach the end. A file whose fingerprint was recorded
when you added it from a folder is matched to its book by itself. Any other waits: the account
page counts the documents waiting for a book, and **This book** under **KOReader** on the
book's page links one. **Make a new sync password** or **Sign out every device** ends every
device's session, the reading apps' below included.

**Borrowing a file from a reading app.** In library mode, a book whose file the library lends
can be borrowed from an app that reads OPDS 2 catalogues, such as Thorium. KOReader reads the
catalogue from version 2026.07 and downloads what you have borrowed, but it cannot borrow:
its **Borrow** button stays greyed out, so borrow in another app first.

1. Make a sync password, as in step 1 above.
2. In the app, add a catalogue (in KOReader, **OPDS catalog**) with the library's address
   followed by `/opds`, such as `https://books.example.org/opds`.
3. When the app asks, give your **Username** and the **sync password**, never your own
   password.

**Books to borrow** lists the files you may borrow, with how many copies are free; borrowing one
offers its download. **Your loans** holds what you have borrowed, each downloadable three times within
48 hours of the borrow. The app sees the books you see in the library, and nothing more.

**A protected file (experimental).** Where the library protects a file with Readium LCP, your
loan of it also offers a licence, once you have set an **LCP passphrase** under **Settings,
Your account**. An app that reads LCP, such as Thorium, opens it, asks for that passphrase
once and shows your hint beside the question. The licence ends with the loan.

If the library sits behind a sign-in portal, KOReader and a reading app have to reach it past
the portal; that is for whoever runs it ([sign-in modes](configuration.md#sign-in-modes)).

## For admins

An admin sees four more screens under **Settings**: **Catalogue sources**, **Public catalogue**,
**Lending** and **Data and accounts**. Everything below is on one of those, unless it says
otherwise.

### The first admin and accounts

The first account created becomes the admin. **Keep its password.** A password reset is
approved by another admin, so a library with exactly one admin has nobody to approve a reset of
that account from inside the app. The way back is a command run in the container, described in
[recovering the only admin](configuration.md#recovering-the-only-admin).

Whether anybody else may create an account is set by the operator
([before you expose it](configuration.md#before-you-expose-it)). Under a directory or a portal,
the operator can name a group whose members are admins
([sign-in modes](configuration.md#sign-in-modes)).

**Password reset requests**, under **Data and accounts**, lists members who asked to be let back
in. **Approve** produces a one time code, shown once and valid until the time beside it, which
you read out to the member; **Decline** refuses. Each account keeps a record of who approved
its reset, which the member can see. This list exists only where the library keeps its own
accounts.

**Member addresses**, under **Settings, Your account**, lists every member's email address, so
you can find the empty one or the typo when somebody's reminders go nowhere.

### Confirming new accounts

Off by default. Under **Data and accounts, Account confirmation**, turn on **Accounts are open to
people outside the household**, and a new account must confirm the address it registered with
before it can sign in. A code is mailed to that address when a mail server is set up
([Reminder channels](#reminder-channels)). Without one, or when mail does not arrive, **Confirm**
beside the account in the same list confirms it, recorded with your name.

Accounts that already exist are unaffected: confirmation is decided when an account is made. An
account a directory signs in has no address for Endpaper to confirm.

### Catalogue sources and logins

**Catalogue sources** decides where a book's details come from.

**Where book details come from** lists every catalogue this build can ask, each with a switch
and a position. Off means never asked. The order is the order they are asked in; it does not
decide which catalogue is believed when two disagree. The line under each one says what it
answers (scans, title searches or both) and which ISBNs it is asked about. Which catalogues there
are, and which need a login, is in [the feature list](featurelist.md#the-catalogue).

**Catalogue logins** stores the username and password a catalogue needs. Logins, and the
secrets other settings hold (the Google Books key, the mail password, the Telegram bot token and
the webhook secret), are encrypted with a key that is never written to the database, so none of
those can be saved until there is one:

1. Press **Create an encryption key**. Endpaper shows a **recovery phrase** of 24 words, once.
2. Write it down and press **I have written it down**. Restoring a backup on another machine
   needs the phrase, under **Enter a recovery phrase**.
3. Under **Add a login for**, choose the catalogue and save its login.

Where a catalogue publishes a login for everybody, Endpaper already uses it; **Use this
library's own login** replaces it with your own. A login the operator set in the environment is
shown as fixed. Where each stored credential lives and how the key is held is in
[catalogue logins](configuration.md#catalogue-logins).

**Google Books** needs an API key: **How do I get a key?** walks through making one in the Google
Cloud console. Paste it under **API key**, and **Enable extra book details** puts **Find more
details** on every book. **Goodreads**, on the same screen, adds a link beside each title that
searches Goodreads.

### Reminder channels

**Lending** sends a digest of overdue loans. Endpaper looks every hour, and an hour with nothing
to chase sends nothing. **Days between reminders for the same loan** sets how often one loan is
chased again.

| Channel | Set up | Private books |
|---|---|---|
| **In the app** | Nothing; on to begin with. A note on the library page and the Overdue page. | Each member sees their own; never another member's. |
| **Email** | **Mail server**, **Port**, **Encryption**, the login, **From address** and **Send reminders to** (one address or several). | Left out, counted. |
| **Telegram** | A bot made with @BotFather: its **Bot token**, and the **Chat id** of the group it was added to. One message to one chat. | Left out, counted. |
| **Webhook** | **Webhook address**, and a **Signing secret** so the receiver can check the message came from here. | Left out, counted. |

Every channel switched on gets the same message. **Send now** sends at once and reports what each
channel did. A channel that stops working says so under its switch, on the Overdue page and,
after a day of failing, on the library page. Mail refuses a password with no encryption, and
certificates are always checked.

### Library mode and the public catalogue

**Public catalogue** holds several switches, and every one is off until you turn it on.

**Library mode** (**Catalogue this library as a library**) is for a library or an archive. It
shows the call number and the subject headings, puts ownership and reading status away, opens
the shelf on the dense list, and turns on MARC import (**Take a catalogue across**) and MARC
export. Every member sees every overdue loan on a book they can see, not only their own. On the
scan page, each record offered by the title search or by a file name lookup names the catalogues it
came from. It publishes nothing.

**Publishing** (**Let anyone search this catalogue**) is a second decision, refused while library
mode is off. Before it publishes, Endpaper shows exactly what a visitor will see and what they
will not:

- Shown: search, and one record per book with its bibliographic facts, tags and classifications.
- Not shown: who owns a book, whether it is lent (unless you show availability, below), who has
  read it, where it is shelved, what it cost, and every note a member wrote.
- Private books and the trash stay private
  ([Private and shared books](#private-and-shared-books)).

Once published, a visitor who is not signed in lands on the catalogue where the login page
would have been, and the login page links it as **Browse the public catalogue**. The catalogue's
**Sign in** opens the login page and returns to the page the visitor was on, and **Set up this
device** opens the choice of staff sign in, a scanning station or a Lectern. **See what a visitor
sees** opens the catalogue. Search engines are told to stay away until **Let search engines
index it** is turned on separately. Turning library mode back off withdraws the catalogue.

**Show whether a book is on the shelf or on loan** adds one line to each published record: on the
shelf, or on loan. It starts off, and it can be turned on only once the catalogue is published. A
title with several copies reads as on the shelf while any public copy is in. A visitor sees
whether it is out now, and one who keeps checking can tell when that changes; nobody sees when it
is due back or who has it, and a private copy counts for nothing.

### A Lectern for visitors

A Lectern is a computer in the reading room that shows visitors the catalogue in the building:
the published records, plus how many copies are on the shelf now and where they stand. It works
while library mode is on, whether or not the catalogue is published online, over HTTPS, and not
while a proxy signs people in. It shows no private book, no due date and no sign in.

To join one, open **Settings**, **Data and accounts**, **Scanning stations**, choose **Lectern for visitors**,
name it, and press **Show a code**. Open the address under the code in the browser that will run
the Lectern; a phone that scans the code opens it in its own browser instead. The code works
once, for five minutes. The Lectern then keeps working for 90 days, until you press **Revoke**
beside it, or until a restore ends it; after that it says its pass has ended, and you join it
again with a new code.

Two minutes after the last touch or key, the Lectern clears itself for the next visitor: the
search, the filters, anything half typed, and the scroll.

To keep the computer on the Lectern and nothing else, start Chromium or Microsoft Edge in kiosk
mode on the Lectern's address, after joining it once in an ordinary window of the same browser.
Joining signs that browser out of Endpaper, so no staff sign in stays on a public computer. A
password the browser itself saved is the browser's, so join from a browser profile nobody signs
in with.

```bash
chromium --kiosk https://library.example/visit
msedge --kiosk https://library.example/visit --edge-kiosk-type=fullscreen
```

Kiosk mode hides the address bar and the browser's menus, so a visitor cannot leave the page. A
computer can also install the Lectern from the browser's install button, which opens it full
screen on the same address. The Lectern's token sits in that browser's storage, and kiosk mode
keeps it out of casual reach: a copy reads the catalogue in the building from anywhere until you
revoke the Lectern, which ends it at once.

### SRU and Z39.50 for other libraries

**SRU** is how another library's software searches a catalogue. A published catalogue answers
it at `/sru` on the same address: a CQL query in, MARCXML records out, and `operation=explain`
tells a client which indexes exist. It exposes exactly what the public catalogue does, behind the
same two switches and one of its own: **Serve this catalogue over SRU**, under *Protocols for
other libraries* on the public catalogue settings page. That switch starts off on a new
installation, and it can be turned on only once the catalogue is published. An installation whose
catalogue was already published when it upgraded to the switch finds it on, so SRU keeps
answering there. With any of the three off, `/sru` answers 404.

**Z39.50 is not served.** It is a binary protocol over raw TCP, and the
[feature list](featurelist.md#deliberately-not-built) says why it is left out. Give another
library the SRU address instead.

**OAI-PMH** is how a union catalogue or an aggregator collects a catalogue rather than
searching it. A published catalogue answers it at `/oai` on the same address, behind the same
two switches and one of its own: **Let aggregators harvest this catalogue over OAI-PMH**, beside
the SRU switch. It starts off on every installation, new or upgraded, and can be turned on only
once the catalogue is published and a **Repository contact address** is saved below the switch.
Every aggregator is shown that address, so use a role address rather than a person's. Give the aggregator the base URL, `https://` and your address
followed by `/oai`; `?verb=Identify` on it shows what the aggregator will see first. Records are
offered as `oai_dc` and `marc21`, and a record that leaves the published catalogue is reported
as deleted, so the aggregator drops it too. With any of the three off, `/oai` answers 404.

### OpenURL and link resolvers

**A link out** to your library: enter its resolver's base address under **Library link
resolver** on the **Catalogue sources** screen, and every book page offers **Find it at my
library**, an OpenURL carrying the book's title, ISBN and DOI. The member's browser follows it;
nothing leaves the server. Empty means no such link.

**A link in** from a resolver: a published catalogue answers OpenURL links at `/openurl` on the
same address, behind the same two switches as the catalogue. Give the resolver or its knowledge
base `https://` and your address followed by `/openurl` as the target's base URL. It reads three
keys, tried in this order:

| Key | Read from |
|---|---|
| DOI | `rft_id=info:doi/...`, or `id=doi:...` |
| ISBN | `rft.isbn`, `isbn`, or `rft_id=urn:ISBN:...`, with or without hyphens; an ISBN-10 and an ISBN-13 each find the other |
| Title | `rft.btitle`, `rft.title` or `title`, whole and case aside; `Title: Subtitle` also finds a book storing the two apart |

The first key that names a published title decides. One title sends the reader to its record,
several to the catalogue's search for them. No match answers 404, and so does a catalogue that
is not published: a private book is never matched, and is never told apart from a missing one.

### Seeing the library as a member

An admin sees more than a member does. To check what an ordinary member sees, make a test
account under **Data and accounts, Test accounts**, with a password you set, and press
**Switch** beside it.

Test accounts are never admins, and a switch accepts nothing else, so nobody can be signed in
as a real member this way. They work under every sign-in mode, which is how an admin whose
directory owns every password still sees a member's view. They are not offered at the login
screen. To come back, choose **Return to my account** in the menu behind a portal, or sign in
again with your own account otherwise.

### Backup and restore in the app

**Data and accounts, Backup**: **Download a backup** writes a full copy of the library, every
book, account, note, loan, reading status and cover. The spreadsheet export is not this: it
carries one row per book.

**A backup is not filtered by privacy.** It carries every member's private books, private
notes, unshared highlights, a key for each highlight they deleted (not its text), reading
status, ratings, dates, progress and talk offers, KOReader positions and Readwise book matches,
so whoever holds the file can read them all. Passwords for signing in here are in it only as
hashes. The mail password, the Telegram bot token, the webhook secret and the Google Books key
are sealed with the encryption key, like saved logins; one saved before this library had a key
is in it as typed until a key is made.

**Restore from a backup** replaces everything in the library with the file, and cannot be
undone; books added since the backup was taken are gone. Saved logins in a backup (a
catalogue's, an OPDS server's, a member's Readwise token) and the four secrets above are sealed,
and readable only with the recovery phrase. Until it is entered, each of the four says on its
settings screen that it has to be entered again, and what uses it stops: Google Books, the
reminders on that channel, and for the mail password every mail the app sends, account mails
included
([Catalogue sources and logins](#catalogue-sources-and-logins)). A restore drops every OPDS
server's login all the same, recovery phrase or not, so type each one again afterwards.

Backing up the data directory from outside the app is in
[data and backups](configuration.md#data-and-backups).

### Folding author spellings and duplicates

Both pages are in the menu, and any member can use them.

**Authors.** Names come from what each book says, so one person can appear under two spellings.
**Probably the same person** suggests groups, with the reason for each. Untick anybody who does
not belong, pick the name to keep, and fold; **Fold the ticked groups** does many groups at once.
Search, tick two names yourself and **Fold into this name** for a pair nobody suggested. **No
book is edited**: a fold is a decision recorded beside the books, survives a re-import, and
**Undo this merge** on the author takes it back.

**Possible duplicates** lists books that look like the same title entered twice, matched on the
title and author rather than the ISBN, so different printings are caught. **Keep this one**
folds the others into it. **This cannot be undone.** Any member can choose which one is kept;
only the member who added a book, or an admin, can fold it into another. A real second copy is
not a duplicate: keep both and they show under **Your copies**.
