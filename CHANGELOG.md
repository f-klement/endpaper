# Changelog

## Unreleased

- Experimental Readium LCP: a member sets their LCP passphrase and its hint under Settings, Your account, a reading app borrowing from the reader feed is offered the loan's LCP licence beside the marked file once the passphrase is set, and the new LCP guide tells the library how to run it.
- The desk gains a Used here mode in library mode that records a copy read in the building without a loan, and the library statistics show reading room loans, uses in the building and every use of the stock together.
- Staff can scan copies and cards on a patron's record: a copy of theirs is returned and any fee it charged is shown at once, to be collected now by a chosen method, cash first, or left open; a copy on the shelf is lent to them; another card opens that patron's record. An admin can lend a copy set aside for another reader, which cancels that pickup and fills the reader's hold again from a copy on the shelf, and a lost copy scanned there is worded.
- Library statistics: admins prepare the yearly return on the 2025 German library statistics form and the ISO 2789 core sheet, typing in what nothing computes, marking which collections hold children's and youth books (an unmarked one leaves lines 24 and 25 partial and is named) and which locations are closed stacks, and printing it or downloading it as CSV. The yearly report mail sets out the computed lines, with staff in full time equivalents such as 2.50, attached as CSV, and links to the return.
- Library statistics: a Digital tab counts file loans, turnaways, downloads, LCP licences and reader app use beside the lendable files held, and lists each licensed file with the share of days every copy was out; a member sees whole months only, and a period with nothing whole to count says so.
- An admin can find a USB printer from a station in Chrome or Edge, and the devices settings list the USB printers each station's browser was granted.
- Admins give each print role (pickup slips, spine labels, item labels, library cards) a paper size or label stock and one or more printers under Settings, Devices, and a refused change is shown in the admin's own language.
- A loan rule can make a renewal wait until a number of days before the due date, and a patron category can set a hard due date that shortens loans and renewals to it; the desk and the patron's card say when a renewal is too soon or the loan is at the hard due date, and a renewal that date leaves unchanged is neither spent nor charged twice.
- Two admin switches queue a spine and an item label when a copy is given its accession number, and a library card when a card number is issued; the label and card dialogs gain Send to the label printer.
- Pickup slips: choose a slip format and layout under Devices and, switched on, queue a slip for every pickup filed; print the queue's slips as one sorted PDF, the oldest 200 at a time, and mark them printed with one press; scan a slip's code to open its patron at the desk and in the desk search.
- Print roles laid out several to a sheet can print in batches, released each minute by the overdue ticker or, where it is off, by each call of the circulation prune, and the print queue says how many things wait with no printer online. The staff channels hear once when print jobs wait a quarter hour with no printer online.
- A patron's record can hand the patron to one phone or station by a hold code shown as a QR code: it works once, within ten minutes, and the hold lasts until ten minutes pass with no scan.
- The desk can take a payment brought for another patron, telling the payer only the total owed and the number of late items, and the patron is mailed the amount and the day, naming the payer only where they asked. A patron's record at the desk opens a view to pay for them that prints the payer a receipt with no title or card, and My card lists what others paid at the desk.
- Staff renew a patron's registration for a year in one action from 30 days before it ends where no yearly card fee is charged, and patrons can be emailed 30 days before their registration ends (off by default).
- Library opening hours take closures over a run of days, once or every year, beside the dated exceptions.
- A collection can move its copies on by itself a set number of days after they were added, so a New shelf empties itself; never into or out of a collection only admins see.
- A legal page, a scanned ISBN and an OpenURL title holding a long run of spaces or punctuation are read without slowing, and a catalogue download no longer writes to disk on the server's event loop. A download refused before the server answers 200, on a redirect off https or a bad status, now leaves no file behind.
- A return scan of a copy that is not out now records an in house use instead of refusing, and puts the copy aside if a patron waits for it; a copy already held for a patron, or a return scanned again within five minutes, is still refused.
- The staff record lists every mail sent to a patron, which one and when, and the patron's export carries them.
- A collection can carry a call number prefix, such as REF, printed atop the spine label of every copy filed there and before the call number in the table, and one copy can carry its own call number in place of its title's class numbers. The call number column sorts by what it shows, members search by a copy's own call number, and in library mode readers see each copy's call number.
- In library mode, a returned copy can show at the desk as being reshelved for a set number of hours before it shows as on the shelf (Settings, Lending, Returns; off by default). It can still be lent and put aside for a hold meanwhile.
- An admin can change the category or the expiry date of many patrons at once from the selection on the patron register.
- A signed in patron keeps a private list of titles from a record in the public catalogue, and reads or prunes it on their own page, at home or at a Lectern. A title the public catalogue stops showing is left off the list until it shows again. The admin's export for a right of access request lists the titles shown, and erasing the patron deletes the list.
- A signed in patron can report a problem with a catalogue record; staff see the reports under Maintenance, oldest first, and mark each done.
- Overdue notices for patrons with no email address can go to the print queue as letters for a window envelope, printed by an admin from the queue and kept in the patron's message log; a switch under Settings, Devices turns it on.
- The statistics Devices tab shows uptime, Lectern use, print volume, printer downtime in opening hours and visitor devices.
- A copy can name which volume or part of its title it is, such as Vol. 3 or Disc 2. The copy panel edits it, the list of a title's copies shows it, and staff see it beside the title on the loans and overdue lists and in a patron's open loans at the desk; readers do not see it.
- A scanned or pasted list of labels, existing numbers or ISBNs becomes a selection in the library: it adds every copy the member may see that it names, at most 500 for its ISBNs together, oldest first, and lists back the codes that named none. Bulk verbs set the condition, lending choice, format, purchase source and purchase date of a selection, each cleared by an empty value.
- Registering a patron warns where one of the same name, or at the admin's form the same email address, is already registered; register again unchanged to register anyway. A patron record can carry a preferred name, shown to staff beside the registered name and never on cards, slips or notices, and the details an admin defines for every patron under the library settings, filled on the patron form.
- A patron can turn off the pickup, due soon and expiry mails on their own card, though not at a Lectern, and staff can on the patron record.
- An admin can undo a CSV or MARC import from Your library: every book the import added goes to the trash together, and each comes back from there. Books it only matched stay.
- A book's copies panel adds several copies in one press, and a delivery preset gives each the same collection, supplier, price and date.
- The public catalogue links a record's authors, series and tags to their lists. Its search narrows by language, each language offered once by name, and, where the library shows availability, to the titles on the shelf now.
- A patron at home can show their library card as a barcode on their phone for the desk to scan, and subscribe a calendar app to the due dates of their loans.
- A book can carry a contents note, read from a MARC record's 505 (or a UNIMARC 327) on import and lookup, shown on the book page and the public catalogue record, written back on MARC export, and filled by a metadata refresh, which never clears it. The search on the shelf, the public catalogue, the visit page, the stocktake and hold searches, and SRU's bare term also find a book by its contents note. A book's description on the member book page keeps its line breaks, as the public page's does. SRU: a bare term now costs 11 of a query's 64 units, so a query holds at most five bare terms where it held twenty one; a phrase under `=` is one term, `any` or `all` make each word one, and `explain` states the count.
- In library mode, an opt in public page, the library in numbers, shows each ended year's totals from the yearly return: the ISO 2789 core figures, never a title, a patron or money, with fewer than five active users read as "fewer than 5". It has its own switch under the public catalogue settings, and a change to an ended year's figures shows there within five minutes.
- The MARC import reads ISO 2709 (`.mrc`) files as well as MARCXML, converted through the YAZ library the image already ships, with a character set override for records whose leader says the wrong thing.
- In library mode, a published catalogue gains a new on the shelf page listing the 24 titles added most recently, with no date, linked from the catalogue footer and on by default; an admin turns it off under the public catalogue settings.
- Experimental OpenAthens sign in for library patrons, through OpenAthens' API connector: a patron signs in with their library account, and OpenAthens is told a pseudonym and the patron's category, nothing else.
- A vendor record set's ebooks appear in the public catalogue and the Lectern only once the set is published, and over SRU or OAI only once that door is open too; closing a set tombstones its records for harvesters.
- Library news: an admin writes news for the public catalogue, each item also shown on the Lectern when ticked.
- Patrons can suggest a title for the library to buy from their account, and staff accept, order or decline each on the Maintain page; behind a library setting, off by default.
- A stocktake records when each copy was last seen, shown beside its accession number, and a copy seen on the shelf while recorded on loan can be returned with one click from the report, which says when the copy is put aside for a hold.
- A stocktake's close no longer returns a claimed loan that was opened during the walk.
- The desk can pick a due date at checkout and change the due date of a loan already out, never before today nor past the hard due date of the patron's category; the book page's lend keeps the same bounds, and every change of a due date is kept with who made it.
- A child patron can name a guarantor, another patron, who reads the child's loans and fees in their own account, pays them at the desk and receives the child's notices; a pickup notice goes to the child's own address where they have one.
- A MARC import reads each record's items (852, 876 and Koha's 952) and a CSV import its barcode and location columns as copies the library owns, the old barcode kept as the copy's existing number; a duplicate barcode refuses that copy alone and is listed in the report, an import is bounded per record and per file, and its preview says how many items the file names.
- A MARC export no longer lists wanted or unconfirmed copies as holdings.
- Staff can block a patron from borrowing, with a reason for staff, a message the patron reads at sign in and an optional last day; a block also refuses new holds and requests, a returned copy passes the blocked patron over, and lifting one keeps it on the record with who lifted it. A patron category can also block borrowing at a number of overdue loans.
- An admin can switch on the patron lifecycle: a patron the library has not seen for 24 months is locked, at 30 anonymised and at 36 deleted, each period adjustable, skipping anyone with a loan out, a fee owing, a pickup or hold waiting or a child still in use; switching it on or shortening a stage shows how many patrons each stage would take and asks to confirm, and an admin can unlock a locked patron.
- A copy carries an alert and a line of accompanying materials, shown with it at every desk scan, a station's included, and on the book page's lend and return; lending a copy marked damaged asks once for confirmation, of whoever hands it over.
- The desk can date a return to an earlier day, up to seven days back: book drop mode dates every return to the last open day, or another day picked, so a book dropped in over a closed weekend owes no late fee for it; a self service station cannot date a return.
- On SQLite, a step a failed operation rolls back is now undone even when its savepoint had been released; it used to stay committed.
- A patron category can suspend borrowing for a number of days per day late, up to a cap, instead of charging an overdue fee; a late renewal, or a later due date typed on a late loan, suspends for the days late so far, and declaring a copy lost suspends for the cap.
- In library mode, a patron category can renew its loans by themselves the day before they fall due, unless a hold, the renewal limit, the hard due date, an expired card, a locked patron, a block or fees stand in the way; a patron may opt out on their card or at the desk, and each run mails them one digest of what renewed and what did not.
- A staff action log on the lending settings page: who registered, changed or closed a patron's record, who took back, renewed or redated a loan, and who changed a setting, and when, kept for twelve months.
- In library mode, an admin can load a vendor's record set file, ISO 2709 or MARCXML up to 256 MiB and 250,000 records, uploaded or read from a mounted folder, through the API in steps a client continues; the screen is to come.
- An admin imports patrons from a CSV exported by another library system, Koha's included, picking in the dialog, in library mode, the category each category code in the file stands for; a row whose card number is taken, withdrawn or repeated, whose code was given no category, or which the registration form would refuse, is listed by row in the report and the rest imports. The import sends no mail and opens no account.
- An admin can withdraw a vendor record set's ebooks to the trash and purge what it withdrew, both in steps a large set repeats, and delete an emptied set.
- An admin decides whether a vendor record set's ebooks appear in the shelf listing without the licensed filter; they are left out by default.
- The book page says when a record is a vendor's licensed ebook, and the public catalogue shows such an ebook as online with its links and the set's note.
- A vendor record sets page under the library settings, to load, publish and withdraw a vendor's ebook package of MARC records.
- Home's ownership filter offers licensed ebooks in library mode.
- The patron import names the most rows one file may hold, says a file too large to send in the reader's language, and sends no category the dialog did not show as picked.
- The staff action log records a secret cleared by a refused settings save, the overdue notices library mode turns on, and a key change whose request later failed; a refused save that wrote the Google switch now clears the lookup cache, and the count a lifecycle change was confirmed with is no longer logged as a setting.
- The staff action log records a settings request whose change was kept, even where the request then failed or its own entries were lost to a failed commit, and none whose only write was rolled back, to a savepoint or whole.
- The server takes a backup of itself each day into BACKUP_DIR (DATA_DIR/backups unless set) and keeps the newest seven; Settings, Data and accounts shows when it last took one and warns an admin, in either mode, when the newest is over two days old or there is none.
- The frontend's type check is now `bun check` (bun 1.5), in place of `tsc`.
- Move one copy onto another title from the Duplicates page without merging; a title left with no copy is removed, and its holds and list entries move to the title the copy joined.
- The desk's checkout of a copy still recorded as out offers to return it and lend it in one step; the previous borrower is charged the late fee a return charges. Where the scan named several copies on loan it asks which copy, and the offer is made at checkout only.

## v0.23.0

_2026-12-08_

Library mode becomes a working circulation system. Patrons have a register of their own, library
cards, an account at /patron with their loans, queues and fees, and a circulation desk that checks
out, returns and renews by scan, with overdue and lost copy fees, holds queues, reading room and
approval collections, loan terms per patron category and per collection, and opening hours that
move a due date off a closed day. Every owned copy carries an accession number and printable
labels, copies share one description with their title, and a stocktake walks a shelf or a
collection. A phone or a public computer joins as a scanning station or a Lectern, and the library
gains a statistics page, a welcome screen, ebook lending from a mounted store with experimental
Readium LCP, an OPDS catalogue, and card validation for EZproxy and SIP2. A published catalogue can
be harvested over OAI-PMH and can harvest another library's, a lookup also asks the Slovak National
Library, the catalogue settings list a curated registry of national and union catalogues, and a
local copy of GND or LCSH supplies subject headings. A book keeps more images beside its cover, a
list of ISBNs can be catalogued from the Scan page, and the camera can read a printed ISBN when a
barcode will not scan. For an operator: `/openapi.json` now needs a signed in member, /docs and
/redoc are gone, the public API's `location` on a listed book is now `locations`, a Postgres
`DATABASE_URL` without `+pg8000` stops startup, and the server logs one JSON object per line by
default.

- The file loan mail is written in the library's language, its dates included; it named the month in English on a German instance.
- A lookup now also asks the Slovak National Library about books from Czech and Slovak publishers, after the Hungarian library and before Open Library; on fifty Slovak books it finds sixteen that no other free catalogue holds.
- A list of ISBNs, pasted or picked as a text or CSV file, can be catalogued from the Scan page: each is looked up at the same pace as a folder of files and waits in the queue for review before anything is added, and ISBNs with a wrong check digit are listed back rather than looked up.
- An author with a Portuguese national library number and no GND, Library of Congress or ORCID number is now looked up in the Biblioteca Nacional de Portugal's authority file by that number.
- Confirming an author's GND number now checks the Portuguese national library number it brings against the Biblioteca Nacional de Portugal's own record, and keeps it only where that record names the same person or links the same VIAF cluster; where the library cannot answer, or answers with an empty record set, the number is kept unchecked.
- Outside library mode an author lookup no longer offers ORCID's researchers for a name the GND and the Library of Congress do not hold; an ORCID iD already stored still resolves.
- When a barcode will not scan, the scan page can read the printed ISBN from the camera instead, in the browser so no picture leaves the device, and offers the number read for confirmation before looking it up; a read whose check digit fails is reported as a misread and offered another read.
- A book keeps up to seven more images beside its cover, such as the back, the spine or a dust jacket, and any of them can be made the shelf cover.
- A replaced cover shows at once rather than after the browser's cache expires.
- The image now ships the licence texts of the third party software it carries, linked from the Appearance page.
- In library mode, each candidate in the title search picker names the catalogue it came from.
- In library mode, a record offered for a file name in the rapid queue names the catalogue it came from, like the title search does.
- The SRU server has its own switch, Serve this catalogue over SRU, under the public catalogue settings. It starts off on a new installation; a deployment already serving SRU finds it on and keeps serving.
- An SRU search by subject is charged by how many tags the public catalogue's books carry on average, so a heavily tagged catalogue refuses a long subject query rather than running it slowly.
- A published catalogue can show whether each book is on the shelf or on loan, never who has it or when it is due back. Turn it on with Show whether a book is on the shelf or on loan, in the public catalogue settings; it starts off.
- A slow catalogue is now given up on after a few seconds of its own rather than after ten, so it holds up a lookup less.
- A Postgres `DATABASE_URL` spelled without `+pg8000` now stops startup with a message naming `postgresql+pg8000://`, instead of an import error about psycopg.
- `/openapi.json` now needs a signed in member; a request with no session answers 401.
- `/docs` and `/redoc`, which the page's security policy kept blank, are gone; the schema stays at `/openapi.json` for a signed in member.
- In library mode, a cataloguer can ask only some of the library's catalogues for one ISBN lookup or one title search.
- The catalogue list in the settings shows how each catalogue is asked: its protocol, its record schema, whether the connection is encrypted, whether it needs a key or a login, and which classifications it supplies. Switching off the only catalogue supplying a classification, or switching every catalogue off, now asks first.
- A catalogue that cannot answer, such as Google Books without its key, no longer counts as a supplier when the settings ask before switching a catalogue off.
- A published catalogue can be harvested by union catalogues and aggregators over OAI-PMH at /oai, which reports changed and withdrawn records. Turn it on with "Let aggregators harvest this catalogue over OAI-PMH" in the public catalogue settings, after setting a repository contact address there; it starts off.
- Restoring a backup into a new PostgreSQL database no longer makes the next book, tag or account fail to save because its id is already taken.
- An admin can add a library's own classification scheme in the library settings, choose how its numbers sort, rename it, and delete it while no book uses it.
- An uploaded Library of Congress MARC file now keeps its Library of Congress subject headings as LCSH classifications.
- A book list link filtering by a classification scheme the library does not have now shows no books rather than every book.
- An admin can download a local copy of GND subjects or LCSH from the library settings, where the licence allows, and refresh it by hand; the copy rides the backup.
- Until a subject vocabulary is copied, the library page points an admin at the settings that download one.
- The library page's offer of a subject vocabulary copy can be dismissed by an admin, for the whole installation.
- While a subject vocabulary copy is being made, the library page says so and links to its progress instead of offering the download.
- A MARC upload from a German speaking catalogue names a subject's vocabulary from its $0, or as LCSH where the local LCSH copy holds the heading.
- A MARC upload stores a Library of Congress subject heading without the full stop that closes it, as the Library of Congress catalogue sends it.
- An LCSH heading imported from MARC before this release keeps no closing full stop, so importing the book again adds no second heading.
- An admin can keep a register of patrons, borrowers with no account, and deleting one keeps their loans' dates and drops their name.
- A staff page for patrons: search, register, edit and erase.
- An admin can lend a book to a registered patron from the loan form, finding them with one search field or registering them there and then.
- An admin sees which patron holds a lent book, by name and card number, and a patron's record lists the books they have out.
- In library mode an admin can harvest another library system's catalogue over OAI-PMH from the library page: the repository, or one set of it, is read first and what a harvest would add and fill in is counted before anything is written; harvested books belong to nobody and are public.
- An OAI-PMH harvest keeps each record's subject headings as suggestions on the Book it created, which an admin confirms or discards on the Book.
- An admin confirms or discards the subject headings a harvest suggests, on each book's page.
- A harvest reads a repository that offers no MARCXML in Dublin Core, and the preview and result say which format it read.
- A harvest's result links to the books that run added.
- The books list filters by origin and by harvest run in library mode, so a member can review the books harvesting, or one run, brought in.
- A harvest cut short by a limit or a busy repository can now be carried on from where it stopped, from the harvest card.
- Catalogue settings list a curated registry of national and union catalogues, each shipped with the date it was last checked answering, and every catalogue gains a Test action that reports only whether it answered, answered nothing, refused or could not be reached. A picked registry catalogue is asked last when a book is looked up by its ISBN, once the other catalogues missed, and a book it supplied names it as its record source.
- The catalogue login settings offer and accept a login only for a catalogue that takes one; storing one for a catalogue that answers without a login, or that uses a key, is refused, since nothing would read it.
- In library mode, a book's headings can be added from a local copy of GND or LCSH, offered as you type; an admin can switch it off.
- Overdue reminders can now email each patron about the loans they hold, private books they borrowed included, on a reminder cadence of its own beside the household's. Switching library mode on turns that and the household email on once, leaving either alone if somebody already set it. A library already in library mode is not changed, so it switches them on itself.
- An author's stored identifiers now say which authority file supplied each one and which second file, if any, tied the same number to the same person; a member's GND number counts as checked by lobid only where lobid's record for it names the author. Identifiers stored earlier read as unrecorded.
- A copy can carry an accession number: select books and choose "Give accession numbers"; the number shows on the copy and finds the copy at /api/books/accession/{code}.
- A circulation desk returns, renews and checks out by scanning a label or an ISBN, with a loan rule; returned loans are deleted after a retention period an admin applies, never before the admin has seen how many a shorter period deletes, and the overdue ticker carries the deletion.
- A renewal at the circulation desk is refused when the same loan was renewed in the last five minutes, so two desks scanning one copy spend one renewal.
- Loans of a public copy deleted by the retention period or with a purged book leave monthly counts per copy, with no borrower and no day, kept for ever and shown to an admin as loan statistics by year, month and copy.
- An admin can join a phone or a second desk as a scanning station by showing a one time QR code; the station can use the scan page and nothing else, and can be revoked at any time.
- A copy of a book now shares one description with its other copies; editing the title of one edits all of them.
- A backup taken before this version still restores, its copies' descriptions joined the way the upgrade joins them.
- A copy's class numbers, subject headings, identifiers and online links are now shared with its other copies, like its title.
- Adding or importing a book whose ISBN only another member's private book holds now makes your own book instead of refusing, and the MARC import and the harvest no longer count such records as left out.
- Merging two of your private copies with different ISBNs keeps the ISBN of the copy merged away as a private note on the one you keep.
- The MARC export writes one record per title rather than one per copy, in a new order, with each copy you can see as a holding: its shelf in 852, its id and label in 876. Its 001 is still a copy's id: the lowest one you can see.
- A catalogue login stored before 2026-09-07 and not opened since is no longer opened and must be typed again.
- In library mode, an admin can give a shipped catalogue the library's own timeout, up to the shipped ceiling, with the shipped bound and the measured time beside it; go back to the shipped list in one action; and read who changed the catalogue configuration and when.
- Every copy of a book now shows one shared cover, and uploading or choosing a cover from a private copy of a book somebody else can see is refused.
- In library mode, with `ALLOW_TYPED_CATALOGUES=true`, an admin can add a catalogue this release does not ship by typing its address on the catalogue settings screen, switch it on or off and remove it. It answers ISBN lookups only, after every other catalogue, and only at a name whose every address is public; a typed Z39.50 catalogue is refused for now, and one restored from a backup arrives switched off.
- A record from a catalogue the library typed names that catalogue by its label on the book page and in the table, and reads as from a catalogue since removed once it is gone; the add form no longer offers Z39.50, which the server refuses until it is measured.
- Scanning pages say what a scan does there, a maintenance screen opens a scanned copy's record, and a joined station can run the desk.
- A copy can be marked damaged or withdrawn, from the record a maintenance scan opens or from its own controls; a withdrawn copy leaves the desk and can be put back on the shelf.
- A withdrawn copy is not lent and not counted as available in the public catalogue, a copy on loan cannot be withdrawn, and a joined station's desk does not lend or renew a private copy.
- A member can walk a shelf location and learn which copies are missing, on loan, misfiled or seen while recorded out, and which scanned codes the catalogue does not hold; a closed stocktake keeps its result.
- A stocktake push answers how many scans it added, a member can list their open stocktakes and holds at most ten at once, and a closed stocktake's report no longer shows another member's copy made private since.
- A joined scanning station no longer lists, counts or names its member's private books: a copy list, a tag, a collection, a location, a held file or an already held match carried only by one reads as absent, and a private book's id answers 404 there.
- A joined scanning station's copy count no longer counts its member's private copies, and its desk return answers 404 for a private copy that is not out instead of saying it is not out, and never lists one in a pick.
- A joined scanning station's desk checkout and renewal answer a private copy as not found, as they do an absent one, and its return of an ISBN naming two private copies out closes the oldest loan instead of listing both.
- A Stocktake mode joins the scanning strip, on a joined station too: choose a shelf, scan what stands on it with a running count, see what is missing, on loan, misfiled, seen while recorded out or unknown, file the misfiled copies on that shelf (not on a station), and close the walk to keep its result.
- Print spine and item labels as a PDF from a selection in the library or from one copy's page.
- A stocktake keeps scans not yet sent across a reload, stops and says so when its walk was closed elsewhere or is full, and "File these here" asks which copies to move, leaving copies matched only by ISBN unticked.
- Admins can add their own label sheets and printer profiles in Your library settings, and print a calibration page that outlines every label where the printer will put it.
- Every copy you own gets its accession number the moment it is added, so it can be found at the desk or in a stocktake before any label is printed.
- In library mode an owned copy's page shows its accession number large, ready to pencil inside the cover.
- Merging a copy you own into an unconfirmed or wanted record keeps the copy's accession number and marks the kept record as owned.
- The print dialog asks which labels came out of the printer and marks those copies printed, and the library filters to owned copies with no spine or item label yet; a copy whose class number changes is listed again for a new spine label.
- On the Collections page an admin can mark a collection not for loan: a member's lend of one of its copies asks once, as for a book marked never lent, and a scanning station refuses it.
- Through the API, a patron registered without a card number is issued one, and a lost card can be replaced so the old number no longer lends; editing a patron's card number retires the old one the same way.
- The desk reads a card number typed in lower case, and says when a scanned card was replaced and should be kept rather than handed back.
- A card number that a scanner would read as a book or a copy is refused.
- Admins can give the library a name and its opening hours, with holidays and closures, on Settings, Library; while library mode is on anybody may read them, for the Lectern's welcome screen.
- In library mode a joined scanning station has a Catalogue mode: a reader at the counter can search the library's catalogue, with how many copies of each title are in and where on the shelves they stand, whether or not the catalogue is published online, and can show only the titles with a copy on the shelves now.
- The published catalogue can be filtered by tag, format, series and sort.
- Public availability and a station's catalogue count every copy the library owns, an ebook or an audiobook file included; a copy of unknown ownership counts for nothing.
- In library mode, over HTTPS, an admin can invite a patron to an account of their own, by mail or on a printed slip, and the patron chooses a username and a password with the invite code; a library web address setting lets the invite mail carry a link.
- At the desk a library card scanned into the code field or read by the camera is held for the next check outs and shown by its last four digits; it is dropped after two minutes without a scan, on a change of mode or once a new card number is typed, a book scanned for check out before a card is refused with "Scan the card first" and can be rescanned at once once the card is held, "Lend it anyway" is offered only while the card it was refused on is still held, and a card scanned anywhere else is named as a library card.
- A copy can record the number stamped or written in it before the app, in its details beside the accession number; the desk, the maintenance scan and a stocktake find the copy by it as by a second label. A number shaped like an accession label, a library card or an ISBN is refused, so a misread one is still answered as unreadable.
- An admin can mark a collection admins only: its copies are seen by admins alone, never lent and never published. A collection cannot be marked while one of its copies is out on loan, and the public catalogue says when a title on a reserved shelf is not for loan.
- The opening hours editor keeps and shows dates up to 400 days past, and holds up to 120 of them, so overdue fees can skip a closed day a loan was late across.
- A due date that would land on a day the library is closed moves to the next open day, once the library's time zone is set.
- The hours form offers to move the loans due on a closed date ahead while a loan is still due on it, and not at all until the library's time zone is set.
- The label sheet list gains sheets for library cards: two sticker sheets, Avery L4785 on A4 and Avery 5997-Face on Letter; two business card sheets, Avery C32011-10 and Avery 5371; and plain A4 and Letter sheets of bank card sized cards to cut, listed as ID-1, A4 and ID-1, Letter, which print with cut marks. A card keeps its text 3 mm in from its edge.
- The loans list and the overdue list answer several times faster on SQLite with a large catalogue.
- The author index and the duplicates report answer faster on a large library.
- A new installation's first admin chooses household or library on a first run screen, and a library picks its kind (public library, school or institution, archive, private collection), which presets its catalogue and reminder switches; Settings can run the setup again. An installation already in use keeps its choice and is not asked.
- Pages open faster: the barcode reader now loads when a camera opens rather than with every page.
- Four house palettes drawn from the materials of the book, Morocco, Emerald Green, Mauveine and Cyanotype, straight after Endpaper in the picker and named in German as Maroquin, Smaragdgrün, Mauvein and Cyanotypie.
- Four more wallpapers: Çintemani, Fleur de Lys and Cracked Ice, its plum blossoms drawn as five separate petals around a centre, under a new Other traditions heading, and Moser's Sternblume among the decorated papers.
- An admin can join a public computer as a Lectern, a catalogue terminal for visitors, from Settings; it lasts 90 days and can be revoked at once. Joining signs that browser out of Endpaper, so no staff session stays on a public computer. A joined Lectern shows the catalogue in the building at /visit, full screen, clears itself two minutes after the last touch, and says its pass has ended rather than offering a login form.
- The first screen opens faster on a first visit, and other screens load when first opened; a screen that cannot load after an update offers a reload.
- When the camera's code cannot load, the scanner says so in its frame and typing the ISBN still works, instead of the whole screen being replaced.
- A crash that reaches the outermost error screen now shows the error page in your language instead of a blank page.
- The MARCXML export no longer sorts the whole library once per page on SQLite.
- Settings, Your library gains an Overdue fees card for an admin in library mode: the switch, the currency, the library's time zone, a lending limit, patron categories with rename and retire, and a grid of rules by category and collection showing which rule an empty cell falls through to. The patron form gains a category and a no fees mark.
- A late return of a patron's loan is charged under the overdue rule it was lent or last renewed under, once even when the return is sent twice at once, and an admin sees what an open late loan would owe. The fee currency cannot change once a rule or a fee stores an amount in it, and the rule list leaves out rules on collections hidden from the admin.
- The patron record shows a patron's fees in library mode and takes a payment, a double click or a retry making one receipt; an admin can waive a fee, add a charge by hand or void a receipt, each with a reason, print a receipt and read the fee log, and settled fees stop naming the patron after the loan retention period.
- The circulation desk marks a card owing fees, with no amount shown, takes a payment from a panel behind the mark, and asks once before lending to a patron whose fees reach the library's limit.
- An admin can set a yearly card fee per patron category and charge it through the API; paying or waiving it in full extends the registration by a year.
- The patron record says "Card fee due" when the desk should ask for the yearly card fee.
- A yearly card fee on a patron's bill and receipt reads "Yearly card fee".
- Voiding a card fee's receipt is refused while a later card fee has moved the registration on from it; void the later receipt first.
- Library cards can be planned and printed as a PDF for selected patrons through the API, on the label sheets and printer profiles, with the library's name, the patron's name and the card number in bars; a setting, off by default, also prints the registration's end date.
- A stocktake finds a copy carrying no code by searching its title, author or ISBN, and choosing it ticks it as seen and gives it an accession number when it has none.
- A stocktake no longer reports a copy as unknown when both its accession label and its existing number are scanned.
- Upgrading gives every owned copy that had no accession number its number, so the bulk action is no longer needed for copies added before numbering.
- Giving accession numbers in bulk leaves a copy whose number another copy already carries unnumbered, rather than failing the whole selection.
- An admin can mark a collection as lent only with an admin's approval. Every member still sees its copies; a member's lend of one asks an admin, who approves or declines it, and a station refuses them. An approved request keeps the loan period asked for, counted from the approval, so it is never issued overdue, and a member cannot make such a copy private. Only an admin files a copy into or out of an approval collection.
- The book page shows a request to lend an approval copy as waiting, then approved or declined, and lets the member withdraw it; admins answer requests there and in a queue on the loans page, where a member also sees and withdraws their own, and the desk says a checkout was sent for approval.
- In library mode every member checks out at the desk.
- On a library whose catalogue is not published, a signed out browser first chooses how the device is used: staff sign in, a scanning station or a Lectern, with the last sign in door remembered.
- A loan to a patron from the book page now respects the loan limit, as a desk checkout does. In library mode a patron category can carry loan terms of its own, set through the API; no screen sets them yet.
- A patron can now sign in at /patron with their username and password, see their first name and when their password was last set, and sign out; thirty minutes without use signs them out. Their page shows them signed out once the library ends their session, and takes their name off the screen as soon as they press Sign out.
- Settings has a Welcome screen page in library mode: up to five pictures for the Lectern, each framed once and previewed on a wide and a portrait screen, with the name, today's hours and the prompt switchable. It asks before deleting a picture, puts a transparent picture on white rather than black, and says so when a picture is too large to send even made smaller.
- A Lectern opens on a welcome screen with the library's pictures, name, today's hours and "Search the catalogue", and returns to it after two minutes untouched; the first touch or key leaves it without pressing anything beneath.
- On a library whose catalogue is published, a visitor who is not signed in lands on the catalogue instead of the login page, with Sign in and Set up this device links; a sign in from the login page now returns to the page the visitor was on, or home, rather than showing the form again.
- In library mode a member can find a patron on the Patrons page by name, by the whole card number or by its last four characters, seeing the name, the card's last four and until when the registration holds.
- A patron now has a surname and given names, and a search for a name finds it whatever its case or accents, so "muller" finds "Müller", and "Müller, Anna", as the list shows it.
- In library mode an admin can record which file in a mounted lending store an ebook is, and the rights basis it may be lent on.
- In library mode the API records a member's loan of an ebook's file for a set loan period, and its early return, one loan per licensed copy held.
- In library mode the loan history retention also deletes file loans that ended before its cutoff, and trashing a Book or withdrawing its file ends the loans of that file.
- In library mode a borrowed EPUB downloads through a link open for 48 hours and three downloads, marked with an opaque loan mark and saved under a name the mark gives; an EPUB too large or in an unsupported compression is refused before a download is counted.
- A PDF in the lending store can now be lent: each download carries the loan's mark in a footer on every page and in the file's metadata, and a PDF that cannot be marked, among them one with an XFA form or an attached file, is not lent.
- In library mode, members and admins can borrow under a patron category's loan terms: its period fills an empty due date and its loan limit applies. Set through the API; no screen sets it yet. A member at their loan limit can no longer lend another copy under a typed name, and two loans made at the same moment can no longer both pass a borrower's limit.
- In library mode an admin can give each patron category loan terms of its own, starting from the default, or return it to the default, and choose which category members and admins borrow under, under Settings, Lending.
- An admin can lend past a borrower's loan limit with "Lend it anyway" at the desk, and the loan records who did.
- Mails, the Telegram digest and admin pages are now written in the library's default language, English or German, where they were English only.
- The public catalogue shows a book's shelf location on a library install, for a copy the library holds.
- The public catalogue and the catalogue in the building list each title once, with every shelf where its copies stand.
- A title with several copies is listed by a copy the library holds, before one it withdrew or never owned.
- The public API's `location` on a listed book is now `locations`, a list of every place a held copy of the title stands.
- A patron who forgot their password asks for a reset code at /patron/reset, by username or email address, or gets a reset slip at the desk, and sets a new one with it. The code goes to the address on their record, and the patron is told by mail whenever their password changes.
- An admin can replace a patron's lost card, which withdraws the old number, and register a patron without typing a number, which issues one; in library mode an admin can also print library cards from the patron register, for one patron, for several ticked, or right after registering or replacing one, and choose whether cards print the registration's end date.
- A device on the landing page can ask an admin to join it; the admin types its code in Settings, Data and accounts.
- A signed in patron's page at /patron shows their open loans with due dates and renewals left, renews a loan as their loan terms allow, lists the returned loans the library still keeps and offers to forget them; the desk's patron form carries the same switch.
- The patron page asks before it forgets a history of returned loans.
- The German patron account, slip and reset pages read their umlauts correctly.
- Approving a request to lend a copy on an approval shelf puts the copy aside for collection instead of lending it, and the request says whether it is being fetched, ready or collected. A copy put aside reads as out at the Lectern, in the copy in filter and in the public availability, and is lent to its own borrower alone.
- An admin can enter a library's Readium LCP server settings and test them (experimental: verified against the test profile only). The password field works like every other stored secret, with its own Save and Remove, and is asked for again after a server address changes or the encryption key is lost, rather than sent to the new address or failing.
- Experimental Readium LCP: link a lendable file to its LCP content id, entered by an admin or posted by `lcpencrypt -notify`, checked with the License Server first.
- In library mode an OPDS 2 reader app such as Thorium can add /opds as a catalogue, signed in with the sync password, to borrow files and download the member's loans; KOReader from 2026.07 lists and downloads loans but does not borrow. A member whose address is not yet confirmed is refused by KOReader sync and the reader feed, as the web app refuses them.
- Staff at the desk open a patron's record with their loan history, what they owe and staff notes, which any staff member adds and an admin corrects or deletes; an admin exports a patron for a right of access request as one JSON file with contact, account, sign ins, loans, fees with every payment and waiver, receipts, loan requests and notes, and the file lists what it leaves out and why.
- A signed in patron can ask for a title to be put aside at the desk, from home or at a Lectern, once per title, and withdraw the request from the book page; a request is refused on an expired card or unpaid fees, and limited to five at a time unless the library's terms say otherwise.
- The desk API gains a holds queue: place a patron in a title's queue, read the queue and cancel a place.
- Lost copies (API only until the buttons arrive): a loan can be declared lost and a copy marked lost or found through the API; a lost copy is not lent, labelled or counted available, and a desk return scan finds it.
- A collection can carry its own loan period and renewals, and a patron category its own on one collection; the copy's shelf outranks the borrower's category.
- An admin can rename a joined device, see whether it is online or when it was last seen, see what it reports of itself, and declare the printers on a station.
- The joined devices moved from Data and accounts to a Settings page of their own, Devices, which keeps their online state current while it is open.
- Deleting or merging away a copy that is out on loan is refused until it is returned, instead of silently ending the loan; a bulk delete leaves such copies where they are.
- The duplicates page marks a copy out on loan and merges the rest of its group without it, and a bulk delete says how many copies stayed because they are out.
- Library mode has a statistics page: copies and titles held, loans issued in a chosen period against the previous one or last year, overdue loans by how late, valid cards for admins, and copies still waiting to be processed.
- EZproxy can ask whether a patron's card number and password are valid.
- Library mode: an imprint, a privacy notice, an accessibility statement with its conformance status and the postal address, written in Settings or linked where the library publishes them, and linked from the public catalogue, every sign in, join and password reset page, the device doors and the Lectern (#872).
- Settings, Lending gains a card for loan terms per collection: each collection's period and renewals, a category's on one collection, and where each falls back to.
- A copy records how it was acquired, and a withdrawn copy when and why it left stock.
- A patron's data export lists every copy put aside for them, titled as their loans are.
- A patron's data export lists every place they held in a queue, titled as their loans are.
- A patron's data export titles each of their loan requests as their loans are, and names who closed a pickup or a hold, who let one past the patron's limit, and when a copy went back to its shelf.
- Card validation can be opened to SIP2 separately from the HTTP door, through the same callers, verdict and limits; the SIP2 listener follows.
- A copy returned or found is put aside for the first patron in its title's queue, and a loan somebody waits for can no longer be renewed.
- A patron lent a copy of a title they wait for leaves its queue.
- Library statistics keep a month end record of the stock, the patron register and the scheduled opening hours, taken on the hourly ticker or by an admin, with months taken late marked as reconstructed; a deployment running the ticker from cron calls the new snapshot route.
- The library statistics gain catalogue, stocktake, device and system tabs: missing fields, record origins, headings to confirm, classification and location hygiene; stocktakes closed, missing rates, misplaced copies and locations not checked in a year; devices joined and labels printed; storage and loans due for pruning.
- A collection can be marked reading room: its copies are lent for the day, due back at the library's closing, and are never renewed, charged or chased by mail; such a loan is marked on the staff digest and the patron's card, and its file is not lent.
- The book page shows who is waiting for a title, the patron record places a hold, and a renewal refused because somebody waits says so.
- The library statistics gain collection and circulation figures: copies per title, format, age, condition, not for loan and ownership; turnover, loans per copy, never lent and idle stock; renewals, returns, late returns, mean loan time and refused renewals; a table per collection, the most lent copies for any period, and a weeding list with a CSV download.
- The desk says a scanned copy is still on loan, or set aside for another reader, instead of a general error.
- The library's time zone is set with its name and opening hours, prefilled from the server's zone, rather than in the fee settings.
- The desk has a fetch inbox: requests to fetch, copies on the counter until their date, and copies to put back, with counts. A copy put aside for a reader can no longer be moved to the trash, as a lent copy cannot.
- A hold or a request is offered a copy that may go home before a reading room copy, and is told when the copy offered is to be read in the room; reading room loans are marked on the loans and overdue lists, at the desk, on the patron record and on the patron's card.
- A reading room copy that comes back while another copy is in goes back to its shelf, and the hold is offered the copy that may go home.
- An admin marks a collection reading room only from its card, and a book filed there offers no due date to pick: it is due back at closing.
- A loan can be claimed returned: it stays open but is no longer chased, its overdue fee stops at the claim, and a stocktake returns it only when it saw that very copy. Renewing a loan claimed returned is refused with its own reason at the desk and on the patron's card.
- The library statistics gain a patrons tab (active borrowers, registrations, lapsed and renewed cards, erasures, cards by category and postcode area, accounts, email and fee exemption) and a requests tab; a group of fewer than five is hidden.
- A copy put back while a patron waits for its title is kept in hand for them, and the fetch inbox lists titles with a copy in to fill a hold, counted in the Desk count.
- The desk return, a put back and a Fill each offer Ready on the copy in hand; where the copy is on a reading room shelf the answer says it is read in the room, and the To fill list marks it.
- A refused cancel of a hold in a title's queue now says the hold no longer waits, rather than that the queue could not load.
- The library statistics gain a money tab, admins alone: fees charged and settled, what is owed by age, what is running on open loans and what was collected against what was charged in the period, with a printable cash up of one day's receipts per till.
- A patron is mailed when a copy put aside for them is ready at the desk, with the last day to collect it, under its own switch in Lending, off by default.
- A loan declared lost charges its patron the copy's replacement and an optional processing fee. A found copy cancels the replacement, and the patron's bill carries what was paid as a refund due.
- The patron record and the Fees box name each lost copy's replacement and processing fee by its title.
- A stocktake can check a collection as well as a shelf location; a restricted collection is offered to admins alone.
- A stocktake of a collection can file the copies it found into that collection; on a marked collection only an admin may. An admin's stocktake picker marks locations holding copies on a reserved or restricted shelf.
- Only an admin files a copy into a reserved, approval or reading room collection, at every door.
- Any member can now register a patron, lend to one by name and take a fee at the desk in library mode.
- A member at the desk may charge a patron's yearly card fee in library mode.
- An admin turns patron validation for EZproxy on, and adds and withdraws its callers, in Settings, Your library.
- A patron is reminded before a copy put aside for them goes back on the shelf, and, under its own switch in Lending, before a loan falls due.
- An admin or a station gives back what was paid for a lost copy once it is found, and an admin voids a refund.
- The cash up and the money tab count a refund as money leaving the till, on the day it is given, and a patron's data export lists their refunds.
- Declaring a loan lost through the API now refuses a field it does not know with 422.
- A patron asking for a title whose copies are all out joins its queue and is told their place in line.
- My card lists the titles a patron waits for, with their place in line, and lets them leave a queue.
- A patron who has a title out is no longer given a second copy of it put aside when they ask again.
- The ready, lapsing and due soon patron emails each show under their switch in Lending whether they are working, and count in the notice tallies.
- On a book with an ISBN or a DOI, a member can ask for a free legal online copy, found through Crossref and Unpaywall, and keep its link and its DOI. An admin sets the contact address Unpaywall asks for in Settings, Catalogue sources; without one only Crossref is asked.
- A patron can pause their place in a queue and keep it, and set the last day they still want the title; a pause running past that day is refused. An admin can set both for a patron.
- An admin sets the longest pause of a hold in Lending, 90 days by default; a longer pause is refused.
- A title with every copy out offers "Join the queue" in the public catalogue.
- A patron who asked to be forgotten is now charged for a late return, and for a loan declared lost its replacement.
- Patrons see their own fees, receipts and refunds on their card, and until when their card is valid where the library shows it; a renewal refused at the fee limit says to see the desk; the overdue mail says what fee these loans have built up so far.
- An admin can look for free legal online copies across the whole library at once, in Settings, Catalogue sources, then keep the offers one at a time or together.
- The loan terms screen sets how many requests one patron may have open, default five, and the desk now holds patrons to the same limit as their own requests.
- A backup taken before the request limit moved onto the loan terms restores with each patron still held to five open requests.
- A SIP2 listener for card validation (login, patron status, patron information), TLS only, off by default.
- A book page can link to the library's own link resolver as "Find it at my library", by OpenURL, once an admin sets its address.
- The server logs one JSON object per line by default, with a request id returned in X-Request-ID and one record per request; LOG_FORMAT and LOG_LEVEL choose the rendering and the level.
- Log lines now carry an `event` name and its fields, and name members, accounts and patrons by id: sign in, account, station, patron door and device sign in lines no longer carry a username, an admin's name, a station label, an LDAP DN or a referral URL, a settings change names the setting and never its value, and a loan, hold or fee is logged only once it is saved.
- The licence texts linked from the Appearance page now include qrcode-generator's MIT licence, which draws the device join codes.
- An admin turns SIP2 on and off in Settings, Your library.
- A patron's own card says how many loans and open requests they may hold, and a refused request says it was the limit of open requests. Under Settings, Lending, the members' borrowing category picker says in the reader's language when the chosen category has since been deleted.
- A library's link resolver can send a reader to a record in the published catalogue by OpenURL, from its DOI, ISBN or title.
- In library mode, the overdue reminder channels can be told how many pickups wait to be fetched and how many held titles wait to be filled, in the overdue reminder and on their own whenever those numbers change, behind a library setting, off by default.
- A library can have long overdue loans declared lost and charged automatically, after a number of days set as `lost_after_days` in the fee settings API.
- The library statistics show authors without an authority identifier, groups of possible duplicate titles, records taken from each catalogue, the last backup built and the last restore, and the schema version; the statistics tabs answer the arrow keys, Home and End.
- A patron can sign in at a Lectern under My card to see their own card; it signs out after 90 seconds untouched and clears the Lectern, after 15 minutes in any case, and on a reload, and its session is refused without that Lectern's own live token.
- Experimental Readium LCP: through the API, a member sets an LCP passphrase and a loan of a linked file is served its licence as an .lcpl file.
- Admins can put every message the server sends in the library's own words, per language, with a live preview (Settings, Messages).
- The library statistics have an hours tab with the scheduled hours, visits, loans per open hour and the busy times over the opening hours. An admin can type visits in per day or month or import a door counter's file, and issue a door counter's token, shown once, that opens the visit import alone.
- Staff can declare a loan lost, record that a borrower claims it came back, and withdraw the claim, from the loans list and a patron's record; a copy with no loan can be marked lost and found again from the book page and a stocktake's lists; the desk says when a refund is due on a found copy whose replacement was paid.
- When an admin changes a patron's email, phone or address, the patron is mailed which details changed and when, never the new values, at the old and the new address.
- An inbox list longer than the page shows says it holds the first of how many.
- Experimental Readium LCP: a file loan's licence is revoked on an early return and once the loan ends, and a licence returned, revoked or cancelled at the server ends its loan; an hourly check reads every open licence, stops at a server that does not answer, and configuration.md names the renewal setting to turn off.
- A patron's own card says when a loan was lost and when they told the desk a loan came back, and asks them to see the desk while a refund is due; the history heading "Returned" is now "Past loans". A Lectern shows that note, and the fees, refunds and receipts it concerns, without any amount.
- A visitor at a Lectern can ask for a title by typing a library card number; the holder hears by mail, a refused request is listed on their account and the staff record, and a Lectern stops taking typed numbers for an hour after ten unknown ones, and until midnight after twenty requests in a day, paging the admins.
- Admins can change or clear a lost copy's replacement when declaring it lost, and see where the amount comes from and the processing fee beside it; Settings, Library, Fees sets the default replacement, the processing fee and after how many days a loan is declared lost; the desk, a station's included, can declare a scanned copy's loan lost, naming the copy as it asks.
- Admins can opt in to a monthly, weekly and yearly report by mail, under Account settings; a report missed on its day goes out on the next run, and the yearly one carries its figures as a CSV.
- Patrons can see their contact details at home, change their phone and address, and change their email address with their password and a code sent to the new one; the old address is told.
- A patron who changes their own phone number or postal address is now mailed which details changed, never the new ones; changing the email address also ends any reset code mailed to the old one.
- The library statistics show pickups and holds: filed, outcomes, fetch and counter times, the put back backlog, holds and their wait, the longest queues, demand per copy, buy signals and requests refused at the limit, and the titles with a queue now.
- The library statistics show loans by door, the desk's load by door, and, for admins, each station's loans, returns and renewals.
- Library statistics: the Stocktake tab, now Losses and stocktake, shows copies lost, claims returned, copies found again and, for admins, replacement charges recovered this period.
- The library statistics count catalogue searches, searches that found nothing, record views, availability asks, SRU and OAI requests, virtual visits to the public catalogue, and each catalogue's ISBN lookups. Admins also see the search terms that found nothing on three days within a fortnight, kept for 90 days.

## v0.22.4

_2026-12-06_

**Fixed: a known security problem in a component this app depends on.** Released automatically and carrying nothing else, because a fix was published for cross-spawn.

- GHSA-W3GC-668G-RF8F (high) in cross-spawn

## v0.22.3

_2026-12-02_

**Fixed: a known security problem in a component this app depends on.** Released automatically and carrying nothing else, because a fix was published for cross-spawn, terser, ws.

- GHSA-GHV9-86VM-4V8M (critical) in cross-spawn
- GHSA-6JPM-P5CQ-9Q44 (medium) in terser
- GHSA-37G9-W4HG-H9QR (high) in ws

## v0.22.2

_2026-11-28_

**Fixed: a known security problem in a component this app depends on.** Released automatically and carrying nothing else, because a fix was published for libxml2.

- CVE-2026-11979 (high) in libxml2
- CVE-2026-86138 (high) in libxml2
- CVE-2026-86139 (high) in libxml2
- CVE-2026-86140 (high) in libxml2
- CVE-2026-86142 (high) in libxml2
- CVE-2026-86143 (high) in libxml2

The fix for libxml2 is in the image rather than in the source: rebuilding at this tag upgrades the operating system packages, and the image is re-scanned and started before anything is published.

## v0.22.1

_2026-11-21_

**Fixed: a known security problem in a component this app depends on.** Released automatically and carrying nothing else, because a fix was published for libxml2.

- CVE-2026-86144 (high) in libxml2

The fix for libxml2 is in the image rather than in the source: rebuilding at this tag upgrades the operating system packages, and the image is re-scanned and started before anything is published.

## v0.22.0

_2026-11-17_

Book lookups ask more catalogues: the Polish, Uruguayan and Hungarian national libraries, the
Royal Danish Library, LIBRIS, BIBSYS, Melinda, SBN and PORBASE, and the author authority lookup
also searches the Library of Congress and ORCID. Deleting for good reaches only books you added,
a merge of duplicates no longer folds away another member's book, and a book records where its
record came from and whether it was changed here since. The scan card warns before saving a book
already in the library, the statistics page shows what the collection cost, the library can be
exported as a single web page that opens offline, and the stored service keys and passwords are
encrypted at rest and in backups. Text containing a NUL character, an id past what a Postgres
column holds and a write the database refuses are answered as refusals rather than failures.
Release images are built from digest pinned base images alone. New documents cover
configuration, everyday use and the architecture.

- The author authority lookup also searches the Library of Congress name authority file,
  listed after the GND's people, and an author confirmed by a Library of Congress number alone
  now resolves to that person on the next lookup.
- The author authority lookup asks ORCID for a name neither the German nor the Library of
  Congress name authority file holds, and stores an ORCID iD a GND record links.
- Confirming a GND number no longer stores an ISNI, Library of Congress number, VIAF cluster or
  Wikidata item where the record links two different ones, rather than keeping the first.
- Confirming a GND number whose record links two Wikidata items no longer stores the one
  Wikidata's own lookup names, and the order the record lists two VIAF clusters, ISNIs or
  Wikidata items in no longer changes what is compared or stored.
- Book lookups also ask the Polish National Library about Polish ISBNs.
- Book lookups also ask LIBRIS, the Swedish union catalogue, which holds Swedish books the other
  free catalogues miss.
- Book lookups ask the National Library of Greece before Open Library about Greek ISBNs, and the
  Austrian National Library before the Czech and Spanish ones about German language ISBNs, so
  those books are found with fewer requests.
- Book lookups ask the Royal Danish Library about Danish ISBNs before Open Library, and find
  Danish books the other free catalogues miss.
- Book lookups also ask BIBSYS, the Norwegian union catalogue, which holds Norwegian books the
  other free catalogues miss.
- Book lookups also ask Melinda, the Finnish union catalogue, which holds Finnish books the
  other free catalogues miss.
- A catalogue record whose extent ends in a bracketed run of unnumbered pages, such as
  `308, [3] p.`, now gives its page count.
- A lookup now also asks the Italian union catalogue (SBN), the Portuguese national union
  catalogue (PORBASE) and the Hungarian national library (OSZK), each only about books from its
  own country, after the Greek, Polish and Danish libraries and before Open Library.
- A catalogue that misses a book can be asked once more with the ten digit ISBN; the three new
  catalogues are, and find a third of their books that way.
- A lookup a Z39.50 catalogue such as the Hungarian national library briefly refuses with a
  temporary error is asked again, up to twice, before the catalogue is reported unavailable.

- **Deleting for good, one book or the whole trash, now reaches only books you added.** Another
  member's deleted book stays in the trash for them, and the trash page no longer offers to
  delete it.

- **An admin can delete for good a book in the trash that no member is recorded as adding**, and
  "Empty the trash" stays on the trash page when more books are in it than the page lists.

- **An admin's "Empty the trash" confirmation now says that it also deletes for good the books in
  the trash nobody is recorded as adding.**

- **A merge of duplicates no longer folds away a book another member added; only they or an admin
  can, and the duplicates page says which entries stay out.**

- **The duplicates page no longer lists, or counts, groups made only of another member's books,
  which you cannot merge, so they can no longer push your own duplicates off the page.**

- **The duplicates page no longer hides a large group whose first twenty entries belong to other
  members when some of its later entries are yours to merge.**

- A cover upload or download whose save fails no longer leaves its image behind to be picked up
  later by a copy or a merge of that book.

- On a Postgres database the classification filter's list of headings and Dewey divisions loads
  again instead of failing.

- An id or an SRU number past what a Postgres column holds is now refused with 422 or an SRU
  diagnostic instead of failing; ids above 2147483647 are refused on SQLite too.

- On a Postgres database a write the database refuses is answered as a refusal instead of failing,
  and a book file of 2 GiB or more can be referenced.

- An after_id cursor past 2147483647 on the cover or identifier backfill is refused with 422 rather
  than failing on a Postgres database.

- Text containing a NUL character sent to any API route is refused with 422 on every database,
  rather than failing on Postgres or being stored on SQLite.

- An SRU rec.id or dc.date term past 2147483647 is answered with a diagnostic on SQLite too, where
  it was searched before.

- A JSON body nested thousands of levels deep is answered with 422 rather than a server error.

- Restoring a backup whose text contains a NUL character drops the character, so a backup taken on
  SQLite can be restored onto Postgres.

- Restoring a backup logs a warning naming each table and column a NUL character was dropped from.

- A CSV import drops a NUL character from the file and imports the rest of it.

- Release images are built without the CI layer cache or a prebuilt YAZ image, from digest pinned
  base images alone, so no other pipeline can alter what a release publishes.

- The release image scan reads the image by the digest the build pushed, so a later push to the
  release tag cannot change what is scanned.

- The statistics page shows what the collection cost, one total per currency, from the copies with a
  recorded price.

- The scan card warns before the save when a book is already in the library, saying whether it has
  the same ISBN or only possibly is the same book by its title and author. It also shows for a
  second copy scanned straight after the first is saved. It is shown on the single scan card only;
  rapid mode still meets a duplicate when it saves.

- The scan form starts each book with the collection, format, condition, tags, ownership, purchase
  source and date of the last book added, each shown and clearable, and says so when a book starts
  private because the last one was.

- The fields the scan form carries from one book to the next, all but the shelf, are kept per
  member, so somebody else signing in on the same browser starts clean. A lookup's suggested tags
  are not carried on to the next book.

- Book lookups also ask the Uruguayan National Library about Uruguayan ISBNs, using the login the
  library publishes; a library with its own account can enter it in Settings instead.

- The library can be exported as a single web page that opens offline, listing title, author,
  year, ISBN, location and reading status. The page's own content policy also refuses form
  submission and a base URL, which its default rule does not cover.

- A book lookup no longer stalls when a catalogue's classification carries a long run of spaces.

- A PDF or KOReader sidecar holding a long run of digits no longer stalls its import.

- The error page uses the app's green accent, and its status line and button meet WCAG AA
  contrast in both light and dark mode.

- A KOReader highlight whose passage or note contains a NUL character is now left out and
  counted, instead of making the whole file's import fail; a chapter name containing one is
  dropped from its highlight.

- A configuration reference, `docs/configuration.md`, lists every environment variable and covers
  the database, sign in, backups, upgrading and recovering the only admin. It explains how to
  upgrade an image pinned by digest, which accounts become admin under LDAP and proxy sign in, how
  to keep the app's port reachable only through the proxy, and the `SQLITE_SYNCHRONOUS` variable.

- A handbook, `docs/handbook.md`, explains how to use Endpaper task by task, and `GLOSSARY.md`
  defines the words it uses.

- The architecture document is rewritten for contributors: a system picture, a contents list,
  diagrams of a request, the privacy seam, the catalogue lookup, imports, sign in, startup and the
  image, Postgres beside SQLite, and a module inventory, import layers and catalogue roster
  generated from the code and checked before every release.

- The feature list says the OPDS sync has no screen yet and is reached through the API.

- The book page no longer offers members a tag delete button that the server would refuse; only
  an admin sees it.

- The Google Books key, the mail password, the Telegram bot token and the webhook secret are now
  encrypted at rest and in backups with the catalogue logins' key. Saving one needs an encryption
  key; one saved earlier is encrypted once a key exists, and a secret no key can open is listed on
  the settings screen to be entered again. The key screen counts "1 settings secret" and "1
  stored login" in the singular, and refusing a new key over a secret the environment supplies
  names the variable to unset.

- The README is now a short front door: what Endpaper is, a quick start and pointers. Installing
  and configuring it is `docs/configuration.md`, using it `docs/handbook.md`. The quick start now
  creates the data directory before the first start, gives the `SECRET_KEY` minimum with a
  command to make one, and says the phone's camera needs HTTPS.

- The Docker Hub page no longer claims an arm64 image: images are built for `linux/amd64` only.

- The active filter indicator on the home page no longer lights for a saved collection filter that
  the book list ignores.

- **A book now records where its record came from, and whether it was changed here since.** The
  source is a catalogue, a file, an import, or typed by hand. The cataloguer's table, the book page
  and the public catalogue show it, and a MARC export names the cataloguing agency in `040` where
  one can be cited. The library mode setting says it shows each record's source.

- **A book added from the scan queue is recorded as changed here when you edited its subjects or
  other details first, or when a catalogue's record was completed from the file's own details.**

## v0.21.3

_2026-11-11_

**Fixed: a known security problem in a component this app depends on.** Released automatically and carrying nothing else, because a fix was published for libxslt.

- CVE-2026-87636 (high) in libxslt
- CVE-2026-9947 (high) in libxslt

The fix for libxslt is in the image rather than in the source: rebuilding at this tag upgrades the operating system packages, and the image is re-scanned and started before anything is published.

## v0.21.2

_2026-10-31_

**Fixed: a known security problem in a component this app depends on.** Released automatically and carrying nothing else, because a fix was published for pyasn1, serialize-javascript.

- GHSA-M5MM-P8H7-M29V (low) in serialize-javascript
- CVE-2026-119196 (high) in pyasn1
- CVE-2026-119194 (high) in pyasn1
- CVE-2026-119197 (high) in pyasn1
- CVE-2026-119195 (high) in pyasn1

## v0.21.1

_2026-10-25_

**Fixed: a known security problem in a component this app depends on.** Released automatically and carrying nothing else, because a fix was published for fast-uri, happy-dom.

- GHSA-W74X-V6F9-J3XG (medium) in fast-uri
- GHSA-XHQ7-XMQJ-769H (low) in fast-uri
- GHSA-WJR9-J795-JXCR (medium) in fast-uri
- GHSA-333X-W4R6-6CRP (low) in fast-uri
- GHSA-834V-8H66-3H79 (high) in happy-dom

## v0.21.0

_2026-10-24_

A security fix in the certificate bundle, an updated SQLite engine for the Calibre library
import, and routine dependency updates. For contributors, both test suites refuse a run nobody
sanctioned, and the frontend is formatted with oxfmt instead of prettier.

- **A known security problem in certifi, the certificate bundle the app trusts, is fixed.**

- **The SQLite engine behind the Calibre library import is updated to sql.js 1.15.1.**

- **Routine dependency updates**, among them FastAPI, Pydantic, SQLAlchemy and cryptography.

- **For contributors: both test suites refuse to start unless `ENDPAPER_SUITE_SANCTIONED` is
  1.** `docs/testing.md` says when and how to set it.

- **For contributors: the frontend is formatted with oxfmt instead of prettier**, behind the
  same `format` and `format:check` scripts.

## v0.20.0

_2026-10-18_

A smaller image whose process cannot rewrite its own code, and three fixes. A title search no
longer returns photographs as books; a failed cover upload in another format keeps the old
cover; deleting a book, emptying the trash or re-adding a trashed ISBN no longer answers an
error when a cover file cannot be removed. The image ships no uv, its process can write only the
data directory, and a local build no longer copies key or environment files from inside
`backend/` or `frontend/`.

- **A title search no longer returns photographs, such as film stills, as books.**

- **A cover upload in a different image format whose save then fails keeps the book's previous
  cover**, where it used to delete it.

- **Permanently deleting a book, emptying the trash or re-adding a trashed ISBN no longer answers
  an error when a cover file cannot be removed after the book is gone**; the failure is logged
  and the leftover file is dead bytes.

- **The image no longer ships uv, and the app's user can write nowhere under `/app` but the data
  directory**, so the image is smaller and the running process cannot rewrite its own code.

- **A local image build no longer copies a `.env`, `.pem` or `.key` file from inside `backend/` or
  `frontend/` into the image.**

## v0.19.0

_2026-10-17_

Imports, the Scan page and the Calibre stack, with the rest of the refactor epic. What a
member sees: a Calibre library brings where its files are and is recognised when imported again,
KOReader and Readwise highlights come in, a book's page shows where its files are, and an import
no longer deletes for good a book another member put in the trash. A book is refused as a
duplicate by its Google Books volume id or its ASIN, and an import that races a merge or
deadlocks asks to be sent again rather than failing with a server error. What an operator sees:
the upgrade's migrations store blank text fields as no value and, on SQLite, rebuild the books
table so a deleted book's id is never reused. For an API client, `POST /api/books/bulk` answers
400 rather than 404 for a bad tag id in the body, and `POST /api/books/{id}/enrich` no longer
sets categories, series or the Google Books reference.

- **Importing or scanning a book that another member added and that is now in the trash no
  longer deletes it for good**; the add is refused instead. The Settings imports list the book
  as in the trash, and the Scan page says it is in the trash and how to add it again, with a link
  to the trash, rather than calling it already in the catalogue. A book you added yourself and
  put in the trash is still replaced, as before.

- **An import or an OPDS sync that meets a merge deleting a book it matched now says nothing was
  imported and asks to send it again**, instead of failing with a server error.

- **On SQLite a deleted book's id is never given to another book**, so a link or a cover that
  named a deleted book can no longer turn up on a new one, and an import racing a merge asks for
  the file again instead of writing the merged away book's reading status onto another book.

- **On the Scan page, a rapid queue row that could not be added, or that was kept as its file
  describes it or under its file name, now says why on a line of its own**, so a long reason is
  no longer cut off after the title. The Calibre and store import cards wrap a long reason the
  same way.

- **Rapid intake no longer offers to take a catalogue record for a file the batch could not
  add**, when that record was held for it before the batch ran.

- **A book added again with a Google Books volume id that a book you can see already carries is
  refused as a duplicate**, instead of being added a second time, whether it comes from a second
  Google Play Books import, a Calibre record or an EPUB carrying the id.

- **A CSV import, a catalogue (MARC) import, an OPDS sync or a merge that deadlocks with another
  change to the same books now says nothing was written and asks to send it again**, instead of
  failing with a server error.

- **A file whose location another book already holds no longer stops a book's other files from
  being recorded**, on the Scan page and in the Calibre import, whether the book was already in
  your library or has just been added. That file is left with the other book and a new sentence
  counts such files. A book just added no longer says that picking the folder again would record
  the rest, and books already in your library say their file locations were recorded except
  where another book held one, rather than claiming every one was.

- **A picked file whose location only a printed copy holds is no longer sent on every add to be
  refused**, and the book's other files are recorded rather than skipped after it, on the Scan
  page and in the Calibre import.

- **On the Scan page, a book already in your library whose files are at the most a book can hold
  now leaves the queue and is counted** in its own sentence, which says some of its file
  locations were not recorded, rather than staying as a failed row that adding again could not
  fix.

- **On the Scan page, adding a file as its own copy no longer calls the copy's location
  unrecorded when another book already holds that location**; the file is counted as left with
  that book.

- **A book refused because it is already in the catalogue as more than one book, or as one you
  cannot see, now says so** on the Scan page and in the Calibre import, instead of the generic
  duplicate message.

- **A scanned barcode no catalogue knows is no longer added with an empty title.** It stays in
  the scan queue, marked not found, and Add all is held while nothing in the queue can be added,
  rather than doing nothing when pressed.

- **When the catalogues cannot be reached, a scanned or typed ISBN offers to try again** (and,
  for one book, to add it by hand) instead of reporting the book as not found. The note beside
  "Look up" on the scan queue says that such a barcode is sent to the catalogues again too.

- **The Scan page's lookup notice names everything it sends to the catalogues**: an audiobook's
  tagged title and author, and the folder name of an untagged audiobook of several files, as
  well as file names and ISBNs.

- **An import no longer counts a book you trashed as skipped.** It lists the row as in the
  trash, so you can restore the book or empty it and import again; the CSV and MARC import
  results name those rows, and the MARC preview no longer counts them as additions.

- **An import that matches two different books no longer updates the one with the lower id.**
  Two books sharing a title, or two editions sharing a title and author, leave the row alone,
  and the CSV and MARC import results list such rows under their own heading; the MARC preview
  no longer counts them as additions. Copies of one book still take the first copy.

- **A book stored with an old ten digit ISBN is matched by an import carrying its thirteen digit
  form**, instead of being added a second time. Adding a book also finds one stored with its
  ISBN written with hyphens or a lower case x, rather than adding it twice.

- **A book added again with an ASIN a Book you can see already carries is refused as a
  duplicate**, so importing a Kindle library twice no longer doubles it. A book added again that
  matches two different books you can see is refused without pointing at either, so the scan
  page and the Calibre import no longer pick one of them.

- **A file reference report fills in what is missing and never replaces a different
  fingerprint** or clears a stored digest, on the report, the folder sweep and a merge alike; a
  merged file keeps the other row's whole fingerprint when its own has none. A report no longer
  lowers `root_confirmed`: once a folder pick corroborated a location, a later bare filename
  report of it leaves the flag true.

- **Reporting a file at a location another book you can see already holds is refused** with
  409 and the code `file_held_elsewhere`, naming that book. The file reference ceiling's 409
  carries the code `reference_ceiling` and now answers with `detail` as an object,
  `{message, code}`, where it was a string, so a client reading `detail` as text has to read
  `detail.message`.

- **Merging books no longer races a file reference report, an enrichment or a MARC import on
  Postgres**, so the kept book cannot end up past its file reference, classification or online
  link ceiling.

- **A Readwise pull that races a highlight being deleted by hand now finishes and leaves the highlight deleted,** rather than failing.

- **A Readwise page listing one highlight under two books no longer fails the pull.** The
  highlight goes to the book that already holds it; where neither does, it is skipped and
  counted.

- **A highlight an import moves to another book stays private,** even when somebody shares it
  at that moment. A share that raced the move used to publish it on the new book.

- **An import that lengthens a shared highlight past the quote limit makes it private,** as a
  share of a passage that long is already refused.

- **A looked up book no longer stores an author line starting with a stray comma.** A MARC,
  BnF or Library of Congress record whose name field held only life dates, such as
  `, 1901-1990`, beside a real author stored `, Jane Doe`; it now stores `Jane Doe`. A Google
  Books or Open Library result with an empty or blank author entry is read the same way, and
  each name from those two is trimmed. A name a source sends with a comma at either end loses
  it, so it no longer leaves an empty name beside the next one. Lines already stored are
  unchanged.

- **A CSV import keeps a book's several authors apart.** An author cell naming two people,
  such as `Terry Pratchett, Neil Gaiman` in this app's own export, was read as one person
  called `Neil Gaiman Terry Pratchett`. The author columns of the exports known to write names
  in display order (Goodreads, StoryGraph, Open Library, BookWyrm, Libib, Openreads and this
  app's own) are now split into names, each losing its life dates and role words; any other
  author column is turned around as before.

- **An Open Library search result whose author arrives as one string rather than a list** no
  longer stores the name letter by letter (`F, r, a, n, k`); it credits nobody, as a Google
  Books result sent the same way already did. A publisher, language or ISBN of the wrong type
  no longer fails the whole search.

- **A Calibre record with no file and no ISBN is recognised when the library is imported again.**
  Both Calibre doors, the Settings import and a library folder picked on the scan page, now read
  each record's `books.uuid` and send it as a `calibre_uuid` identifier. An add carrying one answers
  409, naming the Book, where a Book you can see already carries it. A Book you cannot see, or one
  in your trash, answers as no Book. The identifier shows on the book page as "Calibre reference"
  and can be removed like any other.

- **Books imported before this release carry no uuid, and none can be filled in afterwards**: the
  uuid exists only in your `metadata.db`. So the first import after upgrading adds each record
  with no file and no ISBN once more. Merging the pair moves the uuid onto the Book you keep, and
  from then on that record is recognised.

- **Calibre file references, four fixes.** A book whose files two Books already hold refreshes
  each file on the Book holding it, rather than recording every file again on one of them. On the
  Settings Calibre card, a book already in the library whose files would take it past its sixteen
  file references is counted and said as such, rather than listed as already in the catalogue. On
  the add page, a library folder whose reader cannot be loaded is read file by file, as a folder
  whose index cannot be read is. Two reports of the same new file location at once both succeed,
  rather than one of them failing with a server error.

- **A MARC record's online links come in, show on the book page and go back out.** An imported
  record's `856` fields are kept on the book as links: the address, the record's link text and
  whether the link is the book itself, a version of it or something related. They show on the
  book page under the classification, open in a new tab, and are never fetched. Anybody who may
  edit the book can remove one, after a question; importing the record again puts it back. Only
  addresses starting `http://` or `https://` with a host are kept, at most eight to a book and
  each at most 2,048 bytes as a record writes it. The MARC export writes them back as `856`, and
  writes nothing else there: a member's own file locations never leave in an export. A book on
  the public catalogue carries its links too.

- Picking a folder again on the scan page, or the Calibre library folder in Settings, checks the files Endpaper saved from any folder of that name, whoever saved them. Each one still there is confirmed, and its fingerprint is filled in where none was saved but never replaced. The ones not found are listed, each linked to its book, and are marked missing only when you press "Mark these as missing"; nothing is ever removed. A file moved inside the folder is found by its fingerprint and not listed, and a folder holding none of the saved files is taken for a different folder with the same name, so nothing is checked. Two routes back it: `GET /api/books/digital-references?root_label=` and `POST /api/books/digital-references/sweep`.

- **A member deletes their own highlight on the book page, and it stays deleted.** Each of a
  member's own highlights has a delete control, which asks first. The deletion is remembered by
  the highlight's source and key, so a later KOReader import of the same file leaves it out and
  reports how many it left out, and a Readwise pull that still carries the mark leaves it out
  and counts it among the highlights it skipped. An import still never deletes anything, and
  another member's highlights, shared or not, are untouched.

- **A Calibre library brings where its files are.** Picking the library folder on the Settings
  Calibre card now records each book file the index lists on its book: the file's location in the
  library and KOReader's fingerprint, as for a file picked from a folder on the add page. A book
  whose file is already in the library is recognised before anything is added and its location
  refreshed instead, and a file is never recorded on a book of another kind, such as the
  household's hardcover, whether the file or the ISBN found it: such books are counted and left
  for the add page, which offers each as its own copy. A folder with `metadata.db` at its top,
  picked on the add page, is read through that index the same way: one row for each book, carrying
  every one of its files, through the same queue, holder lookup and landing rule as any picked
  folder. An index that cannot be read leaves an ordinary folder, read file by file, and the page
  says so. Nothing opens the library for writing: the index is read in the browser from the picked
  file. One book's file references are now counted and stored as one step on the server, so two
  reports at once cannot take a book past its sixteen.

- **A book file's own ISBN is looked up in the catalogue.** A book file that states its own ISBN is
  offered the catalogue lookup a scanned barcode gets, through the same paced press as the file
  name lookup. The catalogue's record wins every field it answers, and the file's own fields fill
  only what the record leaves blank. A record whose title shares no significant word with the
  file's is shown on the row rather than taken, and the member uses it or keeps the file's own
  description.

- **Readwise highlights.** A member saves their own Readwise access token on the account page and
  their highlights are pulled once a day, or now from the same page. Pull only: nothing of the
  library leaves the server, only the token, the time of the last pull and the page cursor and
  book ids Readwise itself gave. Highlights arrive private, on the book they belong to, matched by
  an ASIN on exactly one book or else by exactly one book with the same title and first author;
  any other Readwise book is listed on the account page rather than guessed, and a pull stopped
  part way through the export resumes from its page cursor. Deletions at Readwise remove the row,
  and a highlight moved to another book is private again. The token is checked with Readwise
  before it is saved, sealed with the catalogue key, never served back, and goes with its member.
  `ENABLE_READWISE_TICKER=false` stops the daily pull.

- **An author a file writes surname first stays one person.** A file credited `Tolkien, J. R. R.`
  used to add two authors, `Tolkien` and `J. R. R.`, because the credit line is split on commas. A
  file picked on the scan page (EPUB, FB2, MOBI, CBZ, or a PDF whose metadata lists its creators)
  and a Calibre, Kindle or Digital Editions import now send their authors one by one, and the
  library stores that one as `J. R. R. Tolkien`. Kobo, Apple Books, Moon+ Reader, a PDF's single
  author field and an audiobook's artist tag keep one author line, which may name several people,
  and are read as before. A name whose comma comes before a suffix or a company designator such as
  `Martin Luther King, Jr.` or `Acme, Inc.` is no longer reordered on any import and is stored as
  written, so it still reads as two authors until merged. The API takes the list as `authors` on
  `POST /api/books`; sent beside `author`, the two have to agree.

- **KOReader highlights.** Settings, Your library has a card that imports the metadata files
  KOReader keeps beside each book (`metadata.<ext>.lua`), in both the current `annotations`
  shape and the older `bookmarks` and `highlight` pair. The files are read in the browser;
  only the passages, notes and positions are sent. Each file is matched to the one book
  holding the same file by KOReader's fingerprint, and a file no book holds, or more than one
  does, is reported rather than guessed. Highlights arrive private; the book page lists your
  own and those other members shared, and you share or withdraw your own there. Running the
  import again updates the highlights you changed and adds new ones; a highlight deleted in
  KOReader is not deleted here.

- **KOReader keeps your place, and your reading log fills itself in.** Point KOReader's
  progress sync at `/kosync` on your library, signing in with your username and a sync
  password made on your account page; the password is shown once and is never your login.
  Devices pull each other's position as KOReader expects. Once a document is linked to a book,
  a move of a whole percent adds a row to that book's reading log, at most one a day, and
  arriving at the end marks the book read. A password reset signs every device out, and an
  admin can sign a member out of every session and device. A file fingerprinted on exactly
  one book before a device first reports it links itself; any other waits on the book's page
  to be linked once. Everything a device reports is yours alone.

- **Picking a folder again adds nothing twice.** Before anything is added, the scan queue asks
  which books already hold each picked file, by where it is or by its fingerprint, and a row
  already in the library says so. Adding refreshes where that file is on the book that holds it
  instead of making a second book, which a file with no ISBN used to do on every re-pick. The
  fingerprint is KOReader's partial MD5, computed in the browser from at most twelve 1 KiB
  samples of the file and stored beside its location, where everyone who can see the book can
  see it; no byte of the file is sent. A moved or renamed file is recognised by it. A file held
  only by a book of another format is offered as its own copy, as an ISBN match already is.
  `POST /api/books/file-holders` answers the question for up to 500 files at once, from the
  books the caller can see.

- **A book's page shows where its files are.** The Copies group lists each location a folder pick
  reported for this copy: the picked folder and the path beneath it, when it was last reported,
  and since when a browser could not find it. Forget removes one, after asking. Nothing new is
  stored or sent: the list is the one the book's file location routes already served.

- **A picked file no longer lands on a book of another format that shares its ISBN.** An EPUB
  carrying its print ISBN used to have its location written onto the household's hardcover. The
  location is now written to a copy of that book in the file's format, or to one whose format is
  not recorded; otherwise the scan queue says the book is in the library in another format and
  offers to add the file as its own copy, with the location recorded on that copy. Picking the
  same folder again then finds that copy rather than offering another.

- **A digital copy is no longer lent.** A digital copy is an ebook, or an audiobook carrying a
  file reference; an audiobook without one is a disc (the CSV import files audio CDs there) and
  lends as before. A member asks the holder for access, and the holder grants or declines; nothing
  is returned and nothing expires. The holder is the member who added the book when the request
  was made, and stays so if the book is merged into another entry. A grant shares no file: the
  copy changes hands outside Endpaper. A loan already open on a digital copy can still be
  returned. A new loan on one is refused with a 409 carrying `code: digital_copy`.

- **Filling a book in automatically no longer sets its categories, series or Google Books
  reference.** `POST /api/books/{id}/enrich` chooses the record itself, so it now writes what
  Refresh Metadata writes, less the title. Those three come only from an edition a Member picks. A
  book found by its own Google Books id, by that button or by looking books up by their store id,
  still records that id when Google's record carries it, and no longer gets categories or series.
  A store id lookup that Google answers with a different volume is counted as not found and
  changes nothing.

- **The scanner works better with a laptop's front camera.** A camera not known to be rear
  facing shows its preview mirrored and, after six seconds without a read, suggests holding the
  book further back. A camera that reports itself rear facing is unchanged.

- **A failed write on a book's page is no longer hidden by another row's write.** A failed note
  or quote edit or removal, progress removal, or tag or identifier removal used to go unreported
  when a write on another row succeeded after it. It is reported now, and a failed tag delete is
  reported at all, where before no error was shown for it.

- **`POST /api/books/bulk` answers 400 rather than 404 for a tag id in the body that does not
  exist, is out of range or that the caller may not see.** All three give one status and one
  body, as before. An id in the path, as on `POST /api/books/{id}/tags`, still answers 404.
  The route's OpenAPI entry no longer lists a 404.

- **An import fills a field a book stores as empty text, and no longer writes an empty value from
  the file.** CSV, MARC and OPDS imports treated only a missing value as a gap, so a book
  holding an empty string kept it, and an empty cell from the file was written over a missing
  value. Both now follow what enrichment already did.

- **A subtitle, author, publisher, description or series name that is empty or only spaces is
  stored as no value.** Every write of a book does this, including a book created from a MARC,
  OPDS or CSV import and a restored backup, so a cleared field and one never set are the same
  value. Text with something in it keeps its spaces. Blank ones already stored are converted on
  upgrade, and clearing the manual author box on the scan page sends no value.

- **The Z39.50 client library is YAZ 5.38.1**, from 5.38.0. Upstream's changes are to its
  documentation, its build, and its own SRU server, which Endpaper does not use; the client
  Endpaper calls behaves as before.

## v0.18.0

_2026-10-10_

Mostly the refactor epic and what its reviews turned up, so much of what follows is internal
and says so. What an operator sees: LDAP now checks the directory's certificate and host name
and refuses cleartext unless told to allow it, which is breaking, and its entry says what to
set; referrals are no longer followed. What a member sees: an upload, catalogue answer or OPDS
page is refused for more shapes that cost far more memory than their size, a browser that
refuses site storage no longer breaks every page, and a failed write on one row is reported
however many rows were pressed after it.

- **Breaking: LDAP now checks the directory's certificate and host name, and refuses
  cleartext.** Over `ldaps://` or with `LDAP_START_TLS=true`, the directory's certificate must
  chain to a trusted CA and name the host in `LDAP_URL`; the common name counts only when the
  subjectAltName lists no DNS name. Before this any certificate was accepted, so whoever
  answered in the middle collected the bind passwords. A self signed or private CA goes in the
  new `LDAP_CA_FILE`, which replaces the image's trust store, and nothing turns the check off.
  **What an operator must do before upgrading**: a deployment stops signing members in when its
  certificate is self signed or from a private CA and `LDAP_CA_FILE` is unset; when the
  certificate's subjectAltName lists DNS names without the `LDAP_URL` host, such as a cluster
  internal name dialled against a certificate for a public one; or when a home made CA fails
  Python's strict X.509 checks (a CA without key usage or a subject key identifier, or a server
  certificate without an authority key identifier), which needs the certificate reissued. A
  deployment on `ldap://` or `ldapi://` without StartTLS must set `LDAP_ALLOW_CLEARTEXT=true`
  or it will not start, with or without a service account, because every sign in sends the
  member's password. `LDAP_CA_FILE` set without TLS, or naming a file that does not load as a
  CA bundle, also stops the start rather than the first sign in.

- **Breaking: LDAP referrals are no longer followed.** The client used to follow one to any
  host and bind there as the service account, outside every check above. A search answered
  with a referral now finds no member, and the log names the referral. A directory whose user
  base is held by another server is reached by pointing `LDAP_URL` at that server.

- **StartTLS reporting no upgrade stops the connection before the bind.** This is hardening:
  with the bundled LDAP client a real refusal already raised, so no released build sent a
  password this way.

- The API schema documents the 401, 403 and 404 each operation can answer, with a
  `Refusal` body (`{"detail": string}`); the generated client's error types include it.

- **An XML upload, catalogue answer or OPDS page is refused for four more shapes that cost
  far more memory than their size.** A namespace longer than 256 bytes, refused before the
  parse, since one tag declaring it could take hundreds of megabytes; more than 128 distinct
  element and attribute names, which a MARC upload of names never repeated used to pay for at
  about forty times its size; more than 64 attributes on one tag; and elements carrying an
  attribute packed closer than one in every 20 bytes, where the shortest such element repeated
  cost 36.5 times its size. No MARCXML can be that dense, and an Atom summary carrying escaped
  HTML is still read. Separately, the BnF search reader no longer builds a map over every
  element of an answer.

- **Forgetting the credential key no longer reports success while the key stays in force.** A
  system keychain that declined the delete was counted as cleared, and a key file that could
  not be removed answered 500; both now answer 409 naming the store that kept the key.

- **A CSV import cell holding thousands of digits is dropped like any other out of range
  number**, where it failed the whole import with a 500.

- **Rendering the migrations as SQL is refused before it prints anything.** The offline mode
  could not render this chain on either engine and used to fail after printing part of the
  script.

- **A browser that refuses site storage no longer breaks every page.** Reading the session
  threw, so every request failed; it now asks without a token, which behind a sign in portal
  needs none and elsewhere reads as signed out. Signing out with such storage still reaches the
  next screen.

- **A PDF whose metadata stream keeps its decoding parameters as a separate object has its
  embedded metadata read**, the language among it, where it read as having none.

- **Calibre's check against files button opens the folder picker.** It did nothing. While an
  import runs, the import pickers can no longer be reached from the keyboard either, where a
  second pick could take Stop away from an import still writing.

- **A book whose year is 0 no longer shows a bare 0** in its header, and the public page
  leaves such a year off.

- **An error whose message is blank is named in the reader's language**, where it showed an
  alert with no words, or an untranslated one.

- **A book listing one category twice shows it once, and the statistics lists key a row by
  what it counts rather than by its label**, which two tags can share.

- **The Authors page no longer fails on a suggested merge whose key is `toString`**, or any
  other name every object carries.

- **A row with a write out stays disabled until that write answers, whatever is pressed
  before it.** Pressing Put back or Delete for good on a trash row, or Mark Returned on a
  loan, and then on a second row before the first answered, left the first pressable while its
  write was still out. Every row now stays marked until its own write answers, and
  is pressable again as soon as it does, a failed write included. Both loan pages share one
  return action.

- **A failed write on one row is reported even when a later row's write answers.** Pressing Put
  back, Delete for good or Mark Returned on one row and then on a second showed the first row's
  failure only if it was the last to answer, so a refused write could pass with nothing said.
  Each failure now shows its message, and pressing that action again takes it down.

- **An automatic patch release's backend bump ships a lock free of the release age cutoff it
  resolved under**, and refuses the release when dropping the cutoff moves a pin or brings
  back a file uploaded inside the window. The publish job's templates are pinned, so none can
  make it run after a failed image check, and the scan's blindness check counts a lockfile
  only where the scanner files it as a language package. Nothing a member sees moves.

- **Twenty two pages are rendered over every response the committed API schema permits.**
  A page that throws, prints a placeholder such as `undefined` or `NaN`, raises an alert with
  no words, makes a request the schema does not declare, or on a public page asks for an
  operation that needs an account, is refused. It found the blank error, repeated key and
  `toString` defects above. Nothing else a member sees moves.

- **The frontend's property guards read which runner exports draw by parse, checked against
  what the runner really exports, and walk the module graph with the run's own aliases.**
  Nothing a member sees moves.

- **A test of a storage refusal refuses on the storage instance**, where the prototype spy it
  replaced was never called, and the house rules refuse the prototype spy. Nothing a member
  sees moves.

- **Tests reach the rest of what the coverage measurement left unreached, on both sides**,
  and what stays unreached says why where it is left out. Nothing a member sees moves.

- **The longest functions in the backend, its test helpers, the frontend's byte readers,
  settings sections, import cards and page helpers are split into named steps.** Nothing a
  member sees moves beyond the entries above.

- **The guard that finds which readers build a classification heading follows calls through
  imports, annotations and constructors** rather than bare names. Nothing a member sees moves.

- **Five forms the test tree's readers refused although their own tools accept them are read
  as the tools read them.** Nothing a member sees moves.

- **A hand planted defect runs as a mode of the mutation sweep**, on a copy whose runner it
  cannot edit, with the coverage registers off, and counts as caught only where its log names
  a failing test. Nothing a member sees moves.

- **A bounded test run that times out reports a timeout, never a kill**, and the frontend
  suite fits the memory of the smallest test node. Nothing a member sees moves.

- **One reminder channel failing in a way the app did not anticipate no longer stops the
  others.** The overdue digest goes out on the webhook, then mail, then Telegram, and a
  failure that was neither a refused setting nor an unreachable destination used to end the
  whole run: the channels after it sent nothing, the ones before it sent the same digest
  again every hour, and no channel showed as broken. Such a failure is now that channel's
  own, reported with a new reason, `unexpected`, and shown as broken at once; the server log
  names the error's type and where it was raised, and never its message, which can carry a
  webhook's address or a bot token. API callers reading `reason` can meet the new value.

- **A mail username or password with a character outside ASCII is refused as a setting**,
  because the mail library can send no such credential to any server. It used to read as an
  unreachable server and reach the banner after a day at the soonest.

- **A webhook address with an unclosed IPv6 bracket or a port outside 0 to 65535 is refused,
  at save and at send.** The port used to save, and either, which a restore can also write,
  answered 500 on the manual send and stopped the hourly digest before mail, Telegram and the
  health record. The refusal never echoes the address. A port written with an underscore, such as `8_080`, is refused too. Separately, a
  malformed address no longer has part of its path logged as its host, and an
  internationalised one is logged as the name actually dialled.

- **A database error no longer writes stored values to the server log.** Every engine now
  hides the values a statement bound, so a failed write no longer logs a setting's value, a
  bot token or the mail password among them, or a member's text. An unexpected database error
  is logged by the app by its types and the constraint it broke, never the database's own
  message, which on Postgres can quote the conflicting value or the whole row; that includes
  the error a session raises after a failed write, which quotes the first one.

- **A route's crash before its response starts is logged once, by the app, and a validation
  failure without the data that failed.** The server used to log a second copy of every such
  crash with its whole traceback, which for a validation failure carried a member's data. A
  route's error response now also carries the same security headers as every other
  response. A crash after the response has started is still logged by the server.

- **A failed confirmation code mail is logged by its error type alone**, no longer with a
  message that could carry the member's address or a character of the mail password.

- **A damaged upload or backup is answered with its refusal rather than a 500.** A MARC upload
  declaring an encoding Python does not know is refused as the 400 the route documents. A
  backup whose manifest cannot be read, is not a JSON object, or nests past the parser's
  stack is refused before anything is deleted. A cover the restore cannot read is declined
  like a cover it cannot write, where it used to answer 500 on a library whose rows were
  already restored. A stored setting nested past the parser's stack, which a restore can
  write, is read as empty rather than failing every ISBN lookup and the hourly ticker.

- **One catalogue's answer can no longer fail a whole lookup or stall the server.** A response
  whose declared charset decodes to a lone surrogate, or whose JSON carries an escaped one,
  used to answer 500 and drop every other source's answer with it; the surrogate is now
  replaced. The BnF publisher reader and the Google Books reader of a parenthesised series
  took time growing with the square of the field's length on the server's only event loop, a
  32 KB answer costing over a second; both now read in one pass. A parsed XML document may
  nest 32 elements deep at most, in an upload, a catalogue answer and an OPDS page: a deep nest
  cost its parser about forty times its size, and three MARC uploads of it at once grew one
  process past the 512 MiB its container is allowed.

- **A series number written in another script's digits is no longer read from a Google
  Books title**, in either the parenthesised shape or the trailing one.

- **Every backend door a stranger's bytes reach is tested over generated input**, its answer
  held to what it declares and its memory to a factor it declares; the defects above are what
  it found. Nothing else a member sees moves.

- **A suppression comment is read the way ruff reads it, and may not name a rule that polices
  suppression comments.** Nothing a member sees moves.

- **A security finding the backend waives is held by the statement it waives**, and process
  starters no lint rule reports are refused in application code. Nothing a member sees moves.

- **The coverage registers' generated write arrives whole at any length.** Nothing a member
  sees moves.

- **A test run before a push can be bounded in time**, and is by default on a copy of the tree
  with no git history, where a planted defect may never end. Nothing a member sees moves.

- **A test run before a push refuses to start where its verdict could not be written.**
  Nothing a member sees moves.

- **The pipeline's Postgres test selection can be run before a push**, against a Postgres of
  its own. Nothing a member sees moves.

- **Tests reach the complex functions a coverage measurement ranked first**, on both sides.
  Nothing a member sees moves.

- **The exception rules family is now enforced on the backend and the tooling scripts, with two
  of its rules refused for reasons written beside them.** A rule ruff adds to the family later
  arrives enforced. The one asking for an exception class per raise site is refused as a style
  opinion, and the one asking every error log in a handler to carry a traceback is refused on the
  backend because here the traceback is how a caller's value or a credential would reach the log.
  The list that holds such refusals over the whole backend is now asked, like the scripts' one,
  whether each entry still fires, and no list or per file entry on either side may switch off a
  rule that polices a suppression comment. Bidirectional control characters in Python source,
  which make a line read differently from how it runs, are now refused on both sides. Nothing a
  member sees moves.

- **The readers that parse a file a member picks are tested over generated files.** Every reader
  a stranger's file reaches has a property: the zip seam, EPUB, comic archives, both FictionBook
  doors, Google Takeout archives, PDF, MOBI and both audiobook formats, every store's import
  opener, the SQLite seam, the Calibre intake and its description cleaner, the XML catalogue and
  metadata readers, and the name, query and path doors. The oracle is the bounds each reader
  itself declares, held by counting what it reads, inflates and parses rather than by asking
  whether it threw: against the PDF reader from before its inflation budget, which answered a
  decompression bomb with no error, the property fails on the first run. Every bound a reader
  declares has a control that reads past it and must be refused, and a test file whose reader
  declares a bound no control overran fails. Each run draws a fresh seed and writes where it is
  before each example, so a run that hangs names its input. `fast-check` is added as a
  development dependency, pinned exactly, and the build refuses a bundle that loads or emits it,
  in the page and in every worker.

- **A Moon+ Reader pick that is not a zip, or whose database inflates past its limit, is
  reported as one skipped source rather than as a bug in a reader.** Separately, every reader that
  parses an XML document answers a parser that throws on it the way it answers a document that
  does not parse, rather than rejecting. Browsers answer such a document with a parse error; the
  test DOM threw, and the new properties found it in the FictionBook, Kindle and Digital Editions
  readers.

- **The release pipeline refuses a vulnerability scan that could not see.** A scan report that is
  not a report, that has no result for a lockfile the tree owns, or in which an advisory vanished
  from a package that did not move now fails the night rather than reading as clean, and every
  scan of a release reads the ignore file of the tag it starts from.

- **The Telegram bot token and the Google Books key no longer reach the server log.** The HTTP
  client library logs every request it sends at INFO with its full address, the bot token is part
  of the Telegram address and the Books key is a query parameter, so both were written to the log
  on every send and every lookup, successful or not, and a webhook address carrying a token went
  the same way. Those request lines are now off, and a refused catalogue redirect is logged
  without its query. **If you keep this server's logs, treat the bot token and the Books key as
  exposed and replace them.** The price is that the log no longer has a line per outbound
  request, and setting the server's log level to DEBUG does not bring it back.

- **An automatic patch release now carries every fixable advisory, not only the one that
  triggered it.** What starts an unattended release is unchanged, a fixable advisory scored HIGH
  or worse; once one does, every fixable advisory the Python and JavaScript dependency audits
  report goes into the same release. A Python advisory with no fix, rechecked that night and
  established as MEDIUM or LOW, is recorded against that release and package in the tagged commit
  and the release goes ahead; any other unfixable Python advisory, one whose severity could not be
  established included, blocks the release and pages once with the reason. A release the pipeline
  refuses deletes the branch it cut and only that one, and a release is tagged at the commit its
  verification proved green. Every call carrying the pipeline's credentials now goes to a fixed
  host over verified TLS and follows no redirect, where a redirect could previously carry a token
  elsewhere.

- **Every lint suppression list is read, and every backlog count is the linter's own.** Both
  ruff configurations are pinned key by key and value by value, so narrowing a family or
  lengthening a line can no longer switch a check off with every test green, and a second
  configuration file or an ignore file on the lint walk is refused. A rule wrong about every
  tooling script has a list of its own, read by selecting it again, and no list covering a whole
  tree may hold a bandit rule. Every backlog entry, in both ruff configurations and in the
  frontend linter's, states its count and is held equal to what the linter finds with every
  inline directive ignored, so a fix and a new site each move the number in the commit that makes
  it; twelve of the frontend's seventeen counts were wrong when this landed. Nothing a member sees
  moves.

- **The whole pytest style family and the frontend's typed mocks are now enforced, and the
  last test rule in the frontend's lint backlog is gone.** On the backend every rule of the
  family is selected, so one ruff adds later arrives enforced: 148 findings were cleared,
  mostly composite assertions split so a failure names which half failed, and six deliberate
  exceptions carry their reason at the site. On the frontend all 401 test mocks name the
  signature they stand in for, and where one signature repeated through a file it is now
  derived from the component prop itself, so that prop changing shape reddens the test rather
  than leaving its mocks recording the old one; typing them exposed two tests reading a call
  that might not have happened, which now refuse by name. Two ways of switching a lint rule
  off that nothing checked are refused, and the tooling scripts' own refusal assertions now
  name their message. Nothing a member sees moves.

- **A test asserting that something refuses now has to say which refusal it means.** Sixty
  eight assertions across both trees passed on any error of a broad type, so a test named for
  one rule went on passing when a different rule refused first. Each now names the message or
  type it expects, measured from what the code under test actually raised rather than read
  from it, and the linters refuse a new one in either tree. Six assertions that ran only on
  some branches now always run. Two real gaps surfaced: one test of two arms passed with one
  of them deleted, and the cover restore gave two different refusals one message, so no test
  could tell them apart. They now read differently, and a NUL in a restored cover's name is
  refused by the name check rather than by the containment check's fallback. Nothing a member
  sees moves.

- **A book's purchase date no longer shows the day before, and the card and the table now
  spell it the same way.** The Bought on column of the library table rendered the date a copy
  was bought a day early for every member west of Greenwich, and correctly for everyone east
  of it. A purchase date is a calendar date rather than a moment, so it arrives as a bare day
  with no clock and no offset, and the renderer was reading that as midnight UTC and then
  showing it in the reader's own zone, which lands on the previous evening. It is now read as
  the day it names, wherever the reader is. Separately, the card in the grid printed the same
  date as raw ISO text in every language, because it never went through the date formatter at
  all; it now reads like every other date. Nothing else dated moves: every other dated field
  carries the moment it happened.

- **A schema field named for a guarded column is now refused, and no response may carry an
  undeclared key.** The rule that one module alone reads who defined a custom field walked
  the source for the column's name, and a Pydantic field declared with that name is populated
  by reading the row with nothing written in the source to match, so it would have passed the
  rule while making it false. Both halves are closed, including a field renamed onto the
  column by an alias or by a model's alias generator. Nothing in the tree did either, so no
  behaviour changes and nothing a member sees moves.

- **Automated dependency updates can land again, and a generated file stops shadowing the
  lockfile.** `backend/requirements.txt` was an export of `backend/uv.lock` that nothing
  installed from, kept so the source vulnerability scan had a familiar Python lockfile to
  read. The scan already reads the lock itself, and covers every package the export named at
  the same version plus nine more, so the export was a duplicate that three separate
  automated paths kept disagreeing with: one edited the export and never the lock, two moved
  the lock and never the export. A guard comparing the two landed on 2026-09-26 and five
  dependency merge requests failed against it; the other two paths run weekly or on demand
  and had not yet had the occasion to fail, but would have. The export is deleted, so there
  is nothing left to drift.

- **A store identifier backfill no longer lets one library's own presses exhaust the pod.**
  The limit on how many volume lookups it runs at once was justified from a figure about
  one pod's memory and enforced once per request, so nine runs inside the route's own rate
  limit ran fifty four lookups against a pod priced at sixteen. It is one limit for the
  process now. A run that cannot get a slot waits, under a whole batch deadline instead of
  for as long as somebody else's batch takes, and answers with whatever it resolved: the
  counts cover only the books it reached, and the cursor moves over exactly those, so a
  short run cannot skip the books it never looked at. Pressing again resumes there.

- **A catalogue's own punctuation no longer creates a second copy of a book.** A reading
  history import and an OPDS sync fall back to matching on the title when there is no ISBN,
  and they matched it exactly as the feed spelled it, so `Ulysses :` and `[Hamlet]`, which are
  how MARC 245 and a cataloguer write `Ulysses` and `Hamlet`, each arrived as a new book
  beside the one already on the shelf. The marks a catalogue puts at the edge of a title are
  now ignored there, along with case, accent composition and spacing. Punctuation **inside** a
  title is not: `C++` and `C#` are different books, and so are `The Hobbit` and `Hobbit`, so a
  leading article is still kept. Measured over eleven spellings of one book and six pairs of
  genuinely different ones; the wider rules that were considered merged four and five of those
  six.

- **Whether this library may ask an outside catalogue is now one module rather than six hand
  written decisions in the book routes.** A rate limit is charged by the same thing that
  resolves the access, so a route cannot be added with one and not the other, and a request
  refused locally no longer spends a member's catalogue allowance.

- **A stored preference has one owner.** The five browser preferences, the library view, the
  table's column set, the saved searches, which sections a reader folded away and the last
  shelf used, each carried their own key, their own failure handling and their own rule that
  absence means the default; none of them told a reader when it changed, so the library page
  kept a counter to make its own next render re-read what it had just written. They are
  declared through one door now, a write reaches every reader, and the counter is gone.

- **A saved search is applied as the view it names.** Its stored filters are rebuilt field by
  field rather than trusted, which fixes applying one throwing while the page was drawing when
  a stored list filter was not a list, and means a search saved before a filter existed now
  sets that filter to its default instead of leaving whatever the reader happened to have.

- **A single interrupt to the mutation sweep did nothing, and the reason was that the signal
  had no handler to run.** An ignored SIGINT survives `exec` and CPython installs its own
  handler only over `SIG_DFL`, so a sweep launched from a parent that ignores SIGINT, which is
  what POSIX has a shell do to a background job, discarded every interrupt with nothing to
  see: not blocked, not slow, not mishandled. Measured on one node, the same scenario twice
  differing only in the spawning parent: 3.01s to unwind from the default disposition against
  121.10s from an ignoring one, where 121s is the stub arm's own sleep finishing. The tool
  takes SIGINT back at startup, from an inherited ignore and from an inherited block, and says
  which it found. A second stop can no longer unwind the escalation between the TERM and the
  KILL. **The window that left, a stop arriving before the escalation is entered, is closed
  further down this section**, by giving the two stops that had no handler a disposition of
  their own; `docs/decisions.md` records what is covered and what still is not.

- **The rule deciding what a test walk may read is driven over every walk in the test tree,
  not over the six in the file that owns it.** A walk that recurses `backend/` reads the cache
  the pipeline creates there and reports third party code for breaking a rule it has never
  heard of, green on a developer checkout and red only in CI. Of 37 failed pipelines in the
  300 to 2026-09-21, 13 were that one class, repaired once per file across five days. Five
  walks in four modules reached the shared decision and were exercised by nothing; they take
  the tree as a parameter now and are driven against one with each kind of vendored directory
  planted in it, which catches a walk that asks the rule and asks it wrongly. No behaviour
  changes and no test is added: `docs/decisions.md` records what the driving buys and what it
  still does not see.

- **Every operation in the committed schema is now askable by a generator, not only the
  one route a hand written class covers.** `tests/routers/test_books_bulk.py::TestNoVerb
  TurnsAValueIntoA500` crosses every bulk verb with five hostile values and asserts none
  of them is a 500; the same sentence is true of every route that parses a value, and
  there are 139. `backend/tests/api_contract.py` drives `schemathesis` over the committed
  `frontend/openapi.json` and asserts two properties and no third: no generated request is
  a server error, and every response matches the schema that declares it.
  `status_code_conformance` is deliberately not among them, because it would accept either
  a 404 or a 403 for an invisible book and read as though that rule were covered. It runs
  as an ordinary member rather than as an admin, because an admin token answers 200 where
  a member is refused. It is a tool rather than a gate: the collector takes `test_*.py`
  and this is `api_contract.py`, so it runs when somebody names it. What it finds today,
  one server error and thirty operations across three divergence classes, is recorded in
  `docs/decisions.md` rather than fixed here.
- **The first findings of the run above, fixed: one server error and six operations whose
  responses contradicted the schema that declares them.** `PATCH /api/books/{book_id}` with
  `{"title": null}` reached `UPDATE books SET title=NULL`, SQLite refused on the NOT NULL
  constraint, and the unhandled exception handler turned the `IntegrityError` into a **500**
  over a value the edit form lets somebody type. **The defect is the pair and not either
  half**, so the fix is derived from both: `BookDetailsUpdate` reads the NOT NULL columns
  off `Book.__table__` and refuses an explicit null for any field naming one, which is
  `title` and nothing else of its sixteen today. The answer is now a 422 naming the field
  and the row is untouched. `tests/schemas/test_book.py` holds the rule over every request
  body a route writes onto a row, found by the write rather than by the model's name, so
  the next such field is covered on the day it is added rather than on the day somebody
  sends it a null.
- **Fourteen refusals moved off 422, which is the one status this schema declares with a
  body they do not send.** `HTTPValidationError.detail` is an array of validation entries,
  because that is what FastAPI's own body validation sends, and a hand raised
  `HTTPException(detail="...")` sends a sentence: a client generated from the published
  schema was told the wrong shape. The refusals themselves, their wording and what they
  disclose are unchanged, and nothing in the browser reads either status. **The whole class
  moved rather than the four the generator happened to reach**, ten sites in the books
  routes, three in the shared filter parameters and one in the credential key route, and
  `tests/test_errors.py` now refuses the next one: which status is typed as an array is read
  off the schema, and which number a call was given is resolved in the module that wrote it,
  so a rename of the envelope and a new spelling of the constant both fail rather than slip
  past.
- **Two routes that answer with nothing now say so.** `POST /auth/reset/request` and
  `POST /auth/verify/request` answer 202 with an empty body, and the schema documented that
  202 as `application/json`. **The fix is a declaration and not a body**, which is what
  keeps the property those routes exist for: both still answer identically whether or not
  the account exists, and not one byte on the wire moved.
- **The one line a member types has one home, and the two rules it was spelled under are now
  three named ones.** A whitespace collapse written as a join over a split appeared at nine
  sites across seven modules of the API layer, two of them the bodies of private functions
  both called `_one_line` with different post conditions: the custom field one removed every
  control character before collapsing, because a tab inside a stored URL had produced a 200
  with an href no browser can follow, and the export one collapsed alone. Three validators
  cited a sibling's docstring for the rule rather than sharing it. `schemas/common.py` now
  holds `one_line`, `one_line_without_invisible_characters` and
  `one_line_without_any_control_character`, and which one a field takes is stated at the
  field as a decision about what the API accepts.
  **Four fields accept less than they did, all four in the same direction**: a tag name, a
  collection name, the name an author merge keeps and a confirmed authority identifier now
  have the characters that have no width removed before the value is stored, so a name of
  nothing but those is refused with a 422 where it used to be stored as a row nobody could
  see or select. The identifier arm closes a 500: `ck_author_identifiers_bounds` is
  `length(identifier) > 0` and SQLite's `length()` counts up to the first NUL, so an
  identifier led by one was a value to look at and no value to the check, and it reached the
  client as a 500 rather than the 422 that validator exists to answer.
  **A tab is still a word break in all six name fields**, which is the half a single rule
  would have taken silently: only a value that may be rendered as a link wants a tab deleted
  rather than collapsed, and the two sets are derived from `str.isspace`, the predicate the
  collapse itself breaks on, so they cannot overlap or leave a gap. What the custom field
  value accepts is unchanged, measured over the whole C0, DEL and C1 range plus eight
  whitespace and invisible code points outside it, at zero differences against the code this
  replaced. The classification number keeps its own wider refusal at its own site, the
  heading query filter and the `txt` export keep the collapse alone, and each of those three
  carries the reason it is not the others.
- **A CHECK's expression was compared for two tables, and every enum list in the schema was
  outside every rule that reads one.** `TestTheMigrationsAndTheModelsAgree` compared columns,
  nullability and type; the expression, which is what decides whether a row is refused, was
  compared where somebody had written a class for the table or where a token scan picked the
  constraint up on `AS BLOB` or `char(0)`. Measured on the head schema: 30 named CHECKs
  across 14 of the 22 tables, of which those four rules read 14. The house rule on enum
  columns asks only whether both copies bound the column, so a member added to
  `ck_books_ownership` with no revision behind it left all 12 of that class's tests green.
  Both copies are now read in the shape `_declared_checks` already had, the installed one by
  reflection, and compared as an equality in both directions over every named CHECK there is.
  It enumerates nothing, so a constraint added to a model is compared the day it exists, and
  an unnamed one, which neither copy could address, is refused where the schema is read. No
  behaviour changed.
- **The premise under every comparison between `models.py` and a database had three arms and
  a module writing its own DDL was outside all three.** A table count either side of one
  `create_all` call, a stamp against the script directory's head, and a source walk for a
  call named `create_all`: none watches for a raw `execute` of a `CREATE`. The fourth arm
  asks the artefact rather than the source, because a scan for a statement has to enumerate
  what one looks like. Two children report the schema they end up with, one importing the
  application the way uvicorn does and one running the revisions alone, and the two are
  compared as reflected objects. Measured: `init_db` executing
  `CREATE INDEX IF NOT EXISTS ix_books_probe ON books(title)` after the chain reddens the new
  arm alone, with the other three and every column comparison green. No behaviour changed.
- **The MARCXML export stopped loading the whole shelf into memory.** The route resolved
  every visible book at once and handed the list to a writer that built one XML tree over
  all of it, with no cap, no page and no test saying otherwise, while every stated MARC
  bound in the tree was on the import side. The library in library mode is the deployment
  with the most books and this arm materialised all of them for an ordinary account. The
  shelf is now walked 100 rows at a time and written one page at a time: measured through
  the route with descriptions of 200 characters, the peak goes from 55.05 MiB to 1.02 MiB
  at 10,000 books and from 219.06 MiB to 1.05 MiB at 40,000, where the first figure rises
  with the shelf and the second does not, and the wall clock is unchanged to within a few
  percent.
  **The file is complete and its records are unchanged**, which is why paging was taken
  over the cap the import side carries: a cataloguer can split an oversized upload and
  nobody can split their own shelf. **What a page costs at the worst is measured**, with
  every bound read off its declaration rather than guessed, and the worst case is not the
  long description anybody pictures: `ElementTree` writes `&` as `&amp;`, and the `700`
  field repeats once per credited name with nothing bounding the count inside the author
  column's 500 characters, so the same declared maximums are 16,611 bytes a record in ASCII
  and 102,107 with escaping and 250 names. The walk
  resumes on the primary key, because pages of one export are separate reads and both an
  offset and a title lose a book silently when the shelf moves behind the walk; the file
  is therefore in catalogued order where it was in title order. The one thing given up is
  that no failure can be a 500 any more: the opening tag is written before the walk is
  touched, so every failure from there answers 200, the walk's first query included, and
  what it leaves is an unclosed `<collection>` that no parser accepts. Both halves are
  pinned by a test, so a half written exchange is an error at the receiver rather than a
  short file that reads as complete. The guard is what
  reaches the writer, watched at the seam, plus a parse of every production module that
  fails on a call to the whole document writer at all.
- **The Google volume id rule has one home in the browser, and the second job it does is
  pinned where that job is.** `lib/takeout.ts` bound the same twelve character rule as
  `lib/stores.ts` and used it to tell a Play Books sidecar's volume id line from the lines
  beside it; it asks `stores.producedValue` now. The duplicate was deliberate, on the
  argument that folding it would let a widening of the identifier rule widen a line
  discriminator with nothing red. That argument is answered rather than ignored: an arm in
  `tests/lib/takeout.test.ts` says a thirteen character metadata line yields no volume id,
  and widening the rule to thirteen characters now fails 2 of 106 arms, the table's own
  length arm and that one, where the agreement sweep between the two modules stays green.
  The backend guard that held the browser's spelling in step with the server's stopped
  naming files: it censuses every module under `frontend/src` and requires the rule to be
  written in exactly one of them, so a fold is not a failure and a second spelling is. No
  behaviour changed: the two regular expressions were identical.
- **The allowlist for every query reading a table that belongs only to a Book is keyed on
  the statement rather than on a fragment of it.** `BOOK_OWNED_READERS` entries paired a
  substring with the reason that statement is safe, checked with `in` in line order, so an
  edit that kept the substring and dropped the narrowing the reason rests on passed. 1 of
  the 17 entries was ambiguous on the day it was changed, `func.count(DigitalReference.id)`
  in `routers/books.py`, which also matches the flagged reference count four statements
  above it. Entries now carry the whole statement and are compared by equality, which is
  what the folding rules' own table already did.
- **A NUL refusal was accepted as a byte bound and is not one.** Every character ceiling in
  the schema exists for a restore, which inserts through Core and runs no validation, and the
  house rule holding those ceilings cleared one on `instr(col, char(0)) = 0` alone. SQLite's
  `length()` stops at the first NUL, which that clause closes, and also counts one character
  per UTF-8 lead byte while skipping continuation bytes without limit, which it does not:
  measured, `'http://x'` followed by one `0xC0` and a million continuation bytes reports nine
  characters, stores 1,000,009 bytes and carries no NUL at all. The rule now clears a ceiling
  on a byte budget, or on the NUL clause **beside** a charset rule confining the value to one
  byte per character, which is the pair two credential columns already carry and the reason
  `models.py` records for them needing no budget. Three comments stating the old belief are
  corrected at their sites, and four more, in a revision and two test modules this change did
  not own, are recorded in `docs/decisions.md` instead. **One constraint is reported rather
  than cleared and the rule carries it**: `book_identifiers.value` is bounded at sixty
  characters with a NUL clause and no charset rule, so the constraint admits 60 counted
  characters at 1,000,020 bytes. No writer reaches that, an archive's manifest being JSON and
  every value it inserts a string of at most four bytes per character, so the reachable
  maximum is 240 and the gap is what the constraint promises rather than what it lets
  through. Closing it is a schema revision. No behaviour changed.
- **Three text columns had no bound on what reaches the disk, and one address column had no
  rule at all.** `length()` counts one character per UTF-8 lead byte and skips continuation
  bytes without limit, so a character ceiling bounds no bytes and a charset rule bounds no
  size. `book_identifiers.value` admitted 60 counted characters at 1,000,020 bytes;
  `catalogue_targets.isbn_index` and `title_index` were confined to `[A-Za-z0-9._]` with no
  bound of any kind, so the same trick stored a megabyte in either; and
  `catalogue_credentials.envelope` was `Text` with a shape and a floor, which is the ceiling
  the revision before this one recorded as somebody else's question. Each now carries a byte
  bound: 240 on an identifier, 64 on an index name, and **2,825** on an envelope, derived from
  what the two routes that can fill one are allowed to hand `credentials.seal`. That figure is
  recomputed by a test rather than written down twice, and the routes it reads are **found**
  rather than listed: an `ast` pass over the routers takes every handler that calls
  `credentials.put` and reads its own annotated body, so a third route widens the ceiling
  instead of overflowing it. A second case holds the arithmetic against a real `seal` call, so
  a field added to an envelope cannot leave the derivation and the constant agreeing with each
  other and both wrong. **`catalogue_targets.base_url`
  gains the four arms its sibling `opds_servers.base_url` has carried since `b7d4e6f01a95`**,
  where it had none: an archive could put a `file://` address, an address of unbounded length
  or a megabyte behind one lead byte in the column a sync reads. **None of it was reachable
  today** and the revision says so rather than implying otherwise: every writer but
  `backup.restore` binds a Python string, an archive's manifest is JSON, and
  `main.seed_catalogue_targets` overwrites every seeded row on every boot. **No row this
  application could have written can fail the upgrade**, checked per bound rather than
  assumed. The two columns holding a sealed credential's key gain the behavioural probe and
  the DDL comparison that a byte arm gets for free and their own arm never got, and the house
  rule's register of open ceiling defects is now empty.
- **A `GLOB` rule now has to say what a NUL lets it read.** `GLOB` is a C string operation
  and stops at the first NUL exactly as `length()` does, so a refusal of every character
  outside a set is satisfied by `'abc'` followed by a NUL and `'ZZZ!!'`. A new house rule
  requires `instr(col, char(0)) = 0` beside any `GLOB` clause whose pattern does not end in
  `*`, derived from the pattern rather than from the nine clauses the schema has today: a
  trailing `*` absorbs any suffix, so such a clause matches the whole value whenever it
  matches a prefix and truncation can only make it fail, which is why one constraint carries
  no NUL clause on purpose and still passes. A clause the rule cannot parse is reported
  rather than skipped. No behaviour changed.
- **Every command the published documents offer is now checked against the project, and the
  one that told a reader to reformat most of the backend is gone.** `docs/testing.md`
  offered `ruff format` beside the lint step, in the same cell. Nothing here configures that
  verb and no job runs it, so a reader following a published document rewrote 203 of the
  backend's 256 files. `README.md` named the same job correctly and neither document
  pointed at the other. A test now reads every command a published document offers and
  refuses one the project does not run: a `bun run` script against the scripts
  `frontend/package.json` declares, a program under `uv run` against the distributions
  `backend/pyproject.toml` declares or a command this repository invokes, and a verb after
  such a program against the invocation itself. A shape no arm claims fails rather than
  passing. 53 offers across nine documents, all of them real. Naming a command in prose
  stays writable: an offer is a code span headed by a runner, which is what lets a document
  say a command is wrong. `README.md` now points at `docs/testing.md` for the rest.
- **Comment stripping has one home, and a second instrument is refused.** Every rule that
  reads the source tree and asks about code rather than prose now strips it with one
  parser backed function, `frontend/tests/withoutProse.ts`. The tree held a hand written
  character scanner beside it, which was blind to a regex literal and to JSX text, the
  exact class the parser backed one had just been fixed for. It refused nothing the parser
  accepts: measured over the 461 modules under `frontend/src/`, the parser keeps zero
  characters the scanner cut, and the scanner left 728 characters of prose standing in
  three modules that the parser removes, because it tracked strings by quote character and
  a quote inside a regex literal, or a backtick inside a comment, opens one it never
  leaves. A ratchet re-derives on every run which modules match a comment for
  themselves, by running each regex they write against text that is a comment and text
  that is not, so a new one fails by name rather than by inheriting a gap. Ten modules are
  on that list: three strip CSS or JSONC, which this parser cannot read, and seven strip
  TypeScript with the regex pair the home replaced and are a backlog with their
  measurement attached. No application behaviour changed.
- **The unauthenticated feature endpoint stopped sending a flag nothing read.**
  `GET /api/settings/features` is the one endpoint a caller holding no token can read, and it
  carried a Google Books toggle beside that same toggle conjoined with a stored key, so the
  pair told a stranger the toggle was on and no key was stored, which is strictly more than
  the conjunction alone says. Nothing in the client read the raw toggle, and the screen that
  edits it reads the admin record. **Breaking for any client reading that field off this
  endpoint**: it is gone from the response and from the OpenAPI schema, so a regenerated
  client will not compile against it and a hand written one reads `undefined`, which is falsy
  and so behaves as off. `GET /api/settings` is unchanged and still carries the toggle. The
  deliverable is the guard rather than the removal, and it is two guards because neither holds
  alone: one derives every flag's readers from the parse of every module naming the owning
  hook or the generated model, the other is an equality on what the route actually sends,
  which no regeneration can talk out of. Every field now says at its own site what it
  discloses to a caller holding nothing.
- **Both test coverage registers are derived from the run that reads them.** They were
  maintained by retyping figures, so the one document whose whole purpose is to be checkable
  was the one thing in the tree nothing checked. The counts come from the run now: the backend
  census reads the collection the process is already executing rather than starting a second
  one, and the frontend half is a reporter, because no test file there can see another file's
  tasks and the static listing disagrees with the run, 7 against 16. A setup step fails any
  run whose reporters a command line flag replaced, which a pipeline had been doing. The hand
  written descriptions, which are the register's value, are untouched, and nine were added.
  The headline, the rows and the shortfall for the files a published register may not name now
  agree by construction rather than by somebody checking.
- **An OPDS server name's limit has one home.** 100 was written four ways: both arms of the
  check constraint, the column's own width, and the schema constant the route validates
  against. Three of them read the model's constant now, the way the neighbouring address bound
  already did. No migration, because the rendered SQL is byte identical on both dialects, so
  the constraint a deployment carries does not move. The guard is behavioural and runs against
  a migrated database, inserting the widest value the route accepts and the first one it
  refuses for every bounded field, walked off the model's own fields rather than listed:
  comparing a constant with itself proves nothing, and comparing constraint text refuses only
  the spellings it enumerates.
- **The plain text export's line breaks are derived rather than listed.** The flattening was
  right and the guard over it was one enumeration checked against itself: a docstring named
  five line break characters and the five test arms drove the same five, so the one rewrite
  anybody would make, flattening the breaks it can name instead of the whitespace it cannot,
  satisfied both. Measured, that rewrite was caught by nothing. The test sweeps Unicode for
  the code points a line break splits on, parametrises every arm off the result, and plants a
  forged line in eight of the record's ten lines rather than in one.
- **One parameter stopped calling a duration a deadline.** Since the deadline work that word
  has one meaning in the backend, an absolute moment, and one private helper took a length of
  time under it. Renamed rather than converted, because the value goes straight into a slot
  that takes a duration and a conversion would spread the type through a module for no change
  in behaviour. Both are floats, so no type checker can report the swap: a test classifies a
  parameter or argument name as a moment or a duration and reports any call binding one to the
  other's slot, catching it from the body and from the call site alike.
- **The linter ratchet's verdict is evidence rather than an absence.** The test that fails when
  a suppression no longer has a finding read that finding's absence out of a parsed output, and
  an absence has two causes it could not tell apart: on one unchanged tree it returned three
  different answers across four runs, and its failure text tells the reader to delete the
  entry, so acting on a red run deleted live suppressions. Four refusals stand between a run
  and a verdict now, the report is JSON so a document cut short fails to parse rather than
  reading as fewer findings, and a rule that still looks clean is confirmed by a second run
  denying it alone, which errs toward keeping a suppression rather than toward accusing one.
  Which entries count as suppressed is derived from the linter's own printed configuration
  rather than from the one severity spelling the test knew of eleven. Reading the rendered
  output had been finding 20 rule names among 17 rules, three of them quoted source.
- **The publish gate catches an internal directory named through a relative path.** The guard
  refusing a published file that points at a stripped one builds two patterns, and the
  directory arm excluded the path separator from what may sit in front of a name, which is
  what stops a bare word firing on an unrelated directory ending in the same element. Every
  relative reference to one of the five directory shaped entries published. What may precede a
  name is now exactly the segments that name nothing, the empty one and the two dot segments,
  a set closed by how a path resolves rather than by which spellings have been seen, so no arm
  has to be added for the next depth. Two defects found beside it and taken: any published line
  quoting the ignore file's own name exempted itself from the guard, because the exemption
  matched the whole line rather than its path field; and a list entry carrying a bracket built
  its own pattern out of a character class.
- **A mutation sweep, and its grace is a seam.** The harness that checks a guard by breaking
  the code under it is a script now rather than a page of working notes rewritten per review.
  It refuses to report a catch it did not earn, asks its container for a name instead of
  assuming one, and asserts a mutant as byte preservation rather than as a diff alignment:
  deleting `not ` and deleting ` not` yield the identical string, so a diff may align the
  change either side of a shared token and name a span one character outside the node it
  mutated. The wait before a hung mutant is killed is a seam the suite can shorten, clamped so
  the environment can never lengthen it, since an unbounded value turns an escalation into a
  wait and rebuilds the orphan the escalation exists to prevent.
- **The working notes every agent session loads are 68% smaller, and what left them is
  reachable by name.** `CLAUDE.md` was 7,420 words on every turn, of which one section was
  48% and fired on a minority of them. It is 2,294 now, and six skills under `.claude/skills/`
  carry what fires on some turns: the three seat workflow, the guard and mutation rules, how
  to run a suite, the backend and frontend traps, and what the mirror publishes. Each costs
  only its description while it is not in use. Five rules keep their whole text in the always
  loaded file because a pointer that fires one turn late has already lost: a suite never runs
  on the control plane machine, a published file never names a stripped path, the owner is
  paged whenever work stops, a live security tooling change is confirmed first, and work is
  named to the owner rather than numbered. The file now carries the rule that keeps it this size, and every
  skill is self contained so this tree can be lifted out of the checkout it grew in.
- **Three more ruff families, and the one suppression that is now a test.** `S` (flake8-bandit),
  `ASYNC` (flake8-async) and `RUF` (ruff's own rules) join the seven already selected, so the
  application's own Python gets a static security check it did not have. **`ruff` runs from
  `backend/`, so this covers the application and not the twelve Python files in the pipeline
  directory**, which are plumbing and are stripped from the mirror. 24 findings in application
  code, none of them a defect: each is fixed or suppressed at its site with the reason. Two
  suppressions are worth naming. `S314` is refused per XML parse site rather than per family,
  because all three sites already refuse a doctype and cap the bytes off the wire. That argument
  only holds while the rule sees every spelling and it does not, so
  `TestOnlyThreeModulesTurnOutsideXmlIntoATree` carries the half ruff cannot: which modules may
  parse at all, over every entry point and every way a file can bind the module. And the eight
  `assert` statements that exist to narrow a type for the checker are only narrowing while
  CPython keeps them, so `TestNothingStripsAnAssertOutOfTheImage` reads every container surface
  and fails on `python -O` or `PYTHONOPTIMIZE`, refusing any start command or build block it
  cannot read rather than listing the ways one could hide. The `S` family is off in the test
  tree, stated as the family rather than as the twelve codes it fires, since a test tree is
  nothing but assertions and fixture credentials. No behaviour changed.
- **A linter, as a ratchet.** `bun run lint` is oxlint, called by the same script name
  locally and in CI. Three categories are errors and every rule in them is on unless
  `frontend/.oxlintrc.json` names it, so a rule a future version adds arrives enforced. The
  suppression list separates a permanent refusal, carrying the reason the rule is wrong about
  this codebase, from a backlog entry, carrying its count. A test re-derives that list on
  every run and fails when a suppressed rule no longer has a finding, so an entry cannot
  outlive its reason. No existing code changed.
- **A rapid scan can be stopped, and the loop that writes a shelf has one home.** Three
  screens wrote a shelf in bulk, two through `writeBooks` and the third in its own words, and
  the third was the one with no way out: a three hundred row queue is up to six hundred
  sequential requests, against a page that already stops the camera and stops the paced
  lookup. The loop is `lib/bulkWrite.ts` now, taking the write as a callback, so the
  concurrency rule, the stop between books, the progress report and the short count that is
  not damage are one set of rules rather than two sets of words pointing at each other across
  a page folder wall. The rapid queue gains the stop, a `{done} of {total}` beside it, and a
  banner saying a stopped run was stopped and that everything it did not reach is still in the
  queue. A stopped run prunes the rows it walked rather than the rows it offered, which is the
  difference a stop makes and nothing else did. The queue's five figures reach the screen as
  one value.
- **Which columns of `books` mean what is asked for, not written out four times.** The merge's
  absorb, the copy route, Google enrichment and the MARC gap filler each carried their own
  tuple of column names, related to `Book` by nothing, so a column added to the schema joined
  none of them and no diagnostic said so: completeness held by accident of nullability.
  `backend/book_columns.py` partitions all thirty columns into six cells, refuses to import
  when a column is classified nowhere or twice, and the four writers take their sets from it.
  Five of the six cells are checked against a source that is not the cell as well as counted,
  so a column filed one cell over goes red too: the copy facts against `CopyCreate`, the two
  cells an enrichment writes against `BookMatch` in both directions, the row keeping cell
  against the compiled visibility predicate and the foreign key graph, and the cover against
  the one column the copy route cannot carry in its constructor. The border nothing covers,
  `COPY_STANDING` against `ROW_KEEPING`, is named in the tests. No behaviour change: all four
  sets are the same names they were.
- **A pinned setting read through a module that re exported the reader is reported.** The
  guard classified every reader it could reach through the reading module's own bindings and
  walked past `helpers.get_bool(db, key)`, where `helpers` is another module that imported the
  reader. The subject of an attribute call is now resolved to a module of the corpus and asked
  what that module hands out at module scope, which is what separates it from
  `sources.in_force`, a different function of the same name on a subject that hands out
  nothing. A name the reading module also binds itself is not that module and is left alone.
  No application behaviour changes and the clean tree is unchanged at 56 examined calls with
  no unreadable entries.
- **A swapped pair breaks a recovery phrase's checksum for most phrases, not for all.** The
  test asserting it drew a phrase from `generate_phrase()`, so it reddened the pipeline at
  random, 1 run in 220 measured over 20,000 phrases, with a failure reading as a regression in
  recovery phrase validation. It uses a fixed phrase now, and a second arm holds the edge that
  a fixture which stopped being valid would leave the swap refused for the wrong reason. Beside the pin, BIP-39's
  checksum is written out from the specification, so two tests ask that rule which swap to
  make before asserting the refusal, and the assertion is true of every phrase rather than
  of most draws. The wordlist is anchored to the published SHA-256 of the standard's own
  file, because membership word by word pins one literal and not the list, and a permuted
  wordlist keeps every checksum self consistent while deriving a different key from every
  phrase already written down.

- **A queued scan carries the name of what happened, not the sentence.** The scan queue
  stored rendered, translated prose in twelve places, so nothing made the next reason have a
  sentence at all and a row was fixed in the language in force when the file failed.
  `ScannedEntry.reason` is a closed union now and `RapidQueue` chooses the words as it draws
  the row, over a total `Record` per union: a reason with no sentence for a member is a compile
  error. Exactly one arm carries free text, and it is named for what it carries, the server's
  own message. What a thrown value turns out to be is classified once, in `classifyError`,
  which the error line renders and the queue keeps as a name. No sentence a member is shown has
  changed.
- **A bulk verb with no handler is refused when the module loads, naming the verb.** An eighth
  member of `BulkAction` without an entry in the dispatch table was a `KeyError` and a 500 to
  whoever picked it, and no test walked the enum. The table is built through its own
  completeness check now, so the check cannot be dropped on its own, and every verb is driven
  against a hostile argument to assert a refusal rather than a 500.
- **The guard on an imported column's bound asks the table that decides it, and the second
  bound has an observer.** It probed `importing.within_bounds`, which by the time an import
  runs has nothing left to bound: every record reaches it through `Record.__post_init__` and an
  uploaded one through `Record.from_upload` first. The assertion is now that every column the
  MARC importer writes has an entry in `catalogue._TEXT_CEILINGS` or `_NUMBER_RANGES`, which is
  stronger in both directions: a field whose column declares no width no longer reddens it
  falsely, and a field carrying a `BookCreate` bound but no catalogue entry no longer passes
  it. `within_bounds` is kept and is now declared belt rather than policy, and the one bypass it
  can still refuse is driven over each side of every bound those columns have, asserting the
  value the policy says comes back rather than that something changed. No behaviour change.
- **Folding two Books has one door and a declared policy per child.** The merge carried ten
  hand written transfer policies and nothing related them to Book's ten child collections, so
  an eleventh child table was cascade deleted on every merge with nothing red. The child set
  is derived from the foreign keys now, each child declares what a fold does with its rows,
  and an eleventh with no policy fails at import naming the table. No behaviour change: the
  ten policies, their ceilings and their order are what they were.
- **A setting the deployment pins is read where it is pinned.** Ten settings can be fixed from
  the environment, and a reader that consults the environment and one that does not were a
  caller's choice at every site. Nothing went wrong, because all ten were already read
  correctly; what is new is that they cannot quietly stop being. One place had that rule
  written out by hand and now asks for it.
- **A store import no longer computes two things nothing showed anybody.** Five of the six
  device and store readers reported a schema version and a list of fields the file could not
  fill, both dropped before they reached a screen. What a member sees is unchanged: a field a
  device could not record still arrives empty.
- **Cover fetches go through the same address policy the catalogue and OPDS doors use.** Both
  cover walks build their client with `fetch.pinned_client`, which resolves an image service's
  name once per request, admits public addresses only, and connects to the literal that passed,
  so a listed host whose name answers inside the cluster is no longer fetched. A hop is bounded
  by wall clock rather than by a per read timeout, which makes the interactive budget the
  ceiling it always claimed to be: measured, a 1.0 second budget bought 1.973 seconds of a
  download and 7.900 seconds of a candidate check, the second because the probe buffered and
  its loop body ran once, so the clock was never consulted.
- **A cover URL whose host cannot be decoded is refused rather than raised**, on the first hop
  as well as on a redirect. It escaped both cover walks as a `UnicodeError`, which neither
  their own handlers nor the metadata lookup above them catch, so one such URL answered 500 on
  a member's ISBN lookup. `*.googleusercontent.com` is a wildcard on the host list, so this is
  reachable from a URL a member puts on a book.
- **MARC21 field reading is its own module**, `backend/marc_fields.py`. The upload reader and
  the two catalogue profiles read the same fields through `Fields` and `Subfields`, instead of
  `marc.py` reaching past `metadata.py`'s door for 17 private names at 21 sites, which was the
  only module to module private read in the backend. No behaviour change.
- **What a source said about a Book is one record and one door.** `lib/sourceRecord.ts`
  declares the fields a picked file, a store's catalogue and a Calibre index all state, and the
  three family types extend it rather than restating them. `lib/bookRequest.ts` is where that
  record becomes the request's own names, bounded once: the two page modules spelled 34 of
  those bounds and now spell 7. `boundIdentifiers` moved there from the library settings page,
  which was the tree's only import from one page folder into another. No behaviour changes:
  every field and every value is what it was, the Calibre and store bodies byte identical, and
  the file scan draft's key order moves because the spread inserts the shared fields first.
- **Postgres is checked where a release is about to happen**, rather than on every pipeline:
  on a tag and on the unattended patch branch. It is an optional drop in and SQLite is the
  primary target, so paying its wall clock on every push duplicated an addon most changes
  cannot touch.
- **The Socket preflight has one home.** It was spelled in the pipeline and again in the
  unattended patch release's script, each with a comment naming the other, so fixing one left
  the other stale: the nightly run stopped on it and paged. Both callers read the same script
  now, and a house rule allows exactly one file to reach for that host while leaving every
  file free to name it in prose.
- **The parsers and the normalisers are tested over generated input, and the budget that
  makes that honest is itself a test.** Six surfaces gained property based tests through
  `hypothesis`: the ISBN reader, the bibliographic rules every decoder shares, the CQL
  parser and the LIKE escaping the SRU server builds its patterns with, and the two schema
  validators that refuse invisible characters in an identifier and in a call number. 68
  generated tests, running in the ordinary suite at 200 examples each. Measured on the
  `builder` node: **168.70 s** for the whole backend suite, **163.39 s** for the same suite
  with them deselected, and **17.72 s** for the 68 on their own, which includes collecting
  all 7,755. A second profile at 2,000 examples takes those 68 to **46.62 s** and is for the
  run somebody starts on purpose. **Every generator is derived from the rule it is about
  rather than from a list of the ways that rule can be broken**, which is the defect this
  closes: a sweep written by hand is a claim about its own bounds and says nothing about
  them, and one in this tree read `range(0x11000)` as though it covered Unicode, a
  sixteenth of the codepoints. The character classes come from Unicode categories, the
  catalogue wordings from the very patterns under test, and the check digits from the
  arithmetic rather than from the functions being checked. **A property is only a claim
  about what its generator can reach**, so each one about a hostile class ships with a
  witness that fails loudly when the class stops being reachable, and the example budget has
  a floor that is measured from inside a running test rather than read off a settings
  object: a profile quietly dropped to one example is a suite that passes and tests nothing.

- **What makes two books the same book is one rule now, and it was four.** A title and an
  author were folded into a comparison key in four places with four accidental differences, so
  the same pair of books could be a duplicate in one part of the app and two books in another.
  Four defects came out of that, all fixed once rather than four times. A title carrying the
  punctuation a catalogue puts on it, `Ulysses :`, did not match the same title without it,
  which is the ordinary shape of a MARC record rather than an odd one. An accent that arrived
  decomposed was deleted rather than composed, so one spelling of `Les Misérables` keyed two
  ways and one of them collided with a different spelling. The rule that drops a leading
  article from a title was applied to the author as well, folding the surnames `Das Gupta` and
  `Gupta` into one person. Punctuation inside a credit was deleted rather than spaced, so
  `J.R.R. Tolkien` and `J. R. R. Tolkien` were two authors here while an author page has always
  treated them as one. The importer that reads somebody's reading history still matches on the
  title alone and still does not fold it, which is deliberate and now says so.

- **An OPDS feed's authors are stored the way every other import stores them.** It was the one
  path that left a name in catalogue order, so `Herbert, Frank` was filed under the surname
  alone and shared an identity with `Herbert, James`.

- **A reading status now reaches every screen that offers one, or fails to compile.** The
  status names were a `Record` the type could check and the library filter strip and the book's
  status picker each restated the same five as a list it could not, so a sixth status added to
  the backend would have compiled clean and appeared in neither. Both are built from one
  ordered list whose completeness the compiler enforces, and the picker keeps only its icons.
  The order the two screens render is unchanged and is deliberately still written out: taking
  it from the generated enum, which happens to agree today, would let a regeneration reorder
  two screens with nothing to review. The same guard went onto the condition list, which had
  none at all, so a condition added to the backend was unreachable in the copy editor with
  nothing failing.

- **The star rating moved into the book page, which is the only page that uses it, and house
  rule four gained a test.** `src/components/` is now asserted to hold nothing that speaks one
  page's vocabulary or reaches past the framework, a sibling, the translation door and the
  transport.

- **A date is spelled the same way on every screen, in the language the reader chose.** Ten
  components each decided their own date format and six of those calls passed no language at
  all, so the trash page, the admin's reset queue and the account security record rendered
  dates and times in whatever language the browser guessed while every other screen used the
  app's. On this machine that browser guess was a third format belonging to neither catalogue.
  Every rendered date now comes from one module, in four formats that are unchanged from what
  each screen already showed, and a house rule refuses a new one written anywhere else. Two
  tests that looked at a time had built their expected string with the same unlocalised call
  the screen made, so they agreed in every language and were why a green suite never saw this.

- **A language this app does not speak can no longer be stored as the one it renders in.** The
  test for whether a language is supported asked whether the catalogue had the name at all,
  and that question walks the prototype chain, so a stored choice of `toString` passed as
  supported and then indexed the catalogue to a function rather than to a message table. Both
  readers take a string the viewer controls: the stored choice, and the browser's own language
  list. It asks for an own property now, and the arm is parametrised over five names every
  object answers to, because a fix special casing `toString` passes a test naming only
  `toString`. Bounded and self inflicted, since the value comes from the viewer's own storage,
  and pre-existing rather than introduced by the date work whose review seat found it.

- **What the settings hooks hand their cards is now written down.** Eleven hooks across the
  library and data settings routes returned an object whose shape was inferred, which is how
  one of them reached twelve members without anybody remarking on it and how two of them kept
  returning a file nobody read. Each now declares what it returns, and the two pairs that are
  the same shape declare it once between them.

- **The DOM child walk that five file readers had each written for themselves now lives in
  one module**, `frontend/src/lib/elementChildren.ts`, with the measurement that argues for
  it. The EPUB package document, FictionBook and Kindle library readers take it from there;
  the Adobe Digital Editions and comic archive readers still carry their own and are named
  in the rule that holds the count at one. **The structural rule that a member's book file
  cannot reach the network watches the whole directory now**, rather than the reader modules
  it derived by the byte tokens each names: the shared walk names none of those tokens, so a
  `fetch` written into the one module every reader hands its nodes to would have published
  green, where the identical line in any reader it came out of fails. The import arm is
  narrowed to pay for it, because over the whole directory a refusal of any import from the
  generated client false refused nine modules whose only match is a type.

- **The house rule that stops a test module deciding for itself what vendored code is now
  says, in its name and in its failure message, that it covers a walk of any tree.** It
  always did: the walk predicate reads the pattern and never the receiver, and one test
  module already walks the browser's own source under it. No behaviour changed.

- **A ninth kind of queued row on the rapid scan page would have appeared on screen with
  nothing in it.** The scanner's rows go through a fixed set of eight states, and the rules
  over them were written out one comparison at a time: three of the queue's own rules, the
  reading that says a pick is still going, and the queue's own display, which had a line for
  each state that existed and none for anything else. Adding a state compiled clean and was
  silently wrong in all five places at once. The rules and the display are tables keyed on
  the set of states now, so a new one does not compile until somebody says what it means and
  what it looks like. No behaviour changes for the states that exist.

- **The sentence explaining that catalogues list few ebooks could have appeared beside a
  queue it was not true of.** The queue component decided for itself which rows a catalogue
  had no record of, which is the one reading of a row's own fields it still did; every other
  figure on that screen is counted once by the page's hook and rendered. It is counted with
  the rest now, and a test refuses a second reader.

- **The three ordered lists in the page level view types that a set equality test still
  guarded, the formats, the lending answers and the light or dark modes, are refused at
  compile time when they leave a member out, and the refusal names the member.** All five
  such lists in that file are wrapped now. What stays a test is the duplicate entry, which
  the type cannot see because a list naming a member twice still excludes nothing, and the
  sequence, which the type has no opinion on.

- **The key this library holds for one catalogue now reaches only that catalogue.** The
  dispatch for the two catalogues with a JSON API of their own decided who was handed the
  Google Books key by asking whether the source charges per request, which several sources
  can answer yes to, so the next paid catalogue added would have been handed that key and
  would have sent it with its own requests. The other half of the same test handed an unpaid
  source an empty key, which is a valid argument meaning "ask without one", so such a source
  would have asked Google anonymously and reported the answer as a book not found. Neither
  was reachable from anything a reader can do: every catalogue this asks is one of the eleven
  written into the release, and nothing builds another at runtime. A row names the secret its
  own door takes, by whose secret it is, and that is refused at construction where it
  disagrees with the rest of the row. A source that needs a credential and has no door
  carrying one fails the startup check instead of asking without it. Both doors a catalogue
  of this kind answers, the ISBN lookup and the title search, read that one statement on the
  row.

- **A nested test run no longer leaves a worker behind when it is killed for taking too
  long.** The coverage register's own end to end test spawns a whole test runner over a
  fixture library and bounds it with a timeout, and that timeout kills the runner by process
  id: the worker the runner had forked survived it, on the machine the suite's caller runs on,
  with nothing waiting on it to notice. The nested runner now runs its tests in threads of the
  process the timeout can reach, so there is no second process to lose, and an arm asks the
  nested run which process ran its tests rather than trusting the flag that put it there.
  Starting the child in a process group of its own was measured first and is worse here: the
  group is one nothing signals, and leaving the outer run's group is what would stop a signal
  aimed at the suite from reaching the child at all.

- **A vulnerability scanner reads the committed dependency export, and it had drifted fifteen
  distributions behind the lock it claims to come from.** `alembic`, `cryptography`, `ldap3`,
  `pg8000`, `rapidfuzz` and `mnemonic` among them, and eight more pins stood *newer* than the
  lock resolves, so the export had been generated from a resolution this tree no longer has.
  Nothing installs from that file: the image and the suite both sync from the lock. It is
  regenerated, and three arms now compare the two committed artefacts on every run, so an
  export that stops describing the lock is red rather than quietly audited.

- **The MARC and OPDS importers carry the typed catalogue record all the way to the write**,
  instead of turning it back into an untyped dictionary one module short of the row. Nothing
  about what an import does changes. The dictionary's eleven keys were the only thing stopping
  a write reaching a column the importer has no business setting, by raising when it was asked
  for one, so that accident is replaced by a rule that reads the module and says which columns
  a write may name.

- **The developer documentation has a generated index of its decisions register.** One row per
  heading, with the section it sits under, a link to it, and how many words the entry is. Every
  session is told to read the relevant entry before changing anything, and nothing said which
  entry or how large one is: they run from one paragraph to longer than most of the rest of the
  file. It is generated from the register's own headings and regenerated rather than edited, and
  the suite is red until a change to the register is followed by a regeneration.

- **A book can be created with a list of subjects.** They are stored as supplied and
  interpreted by nothing: no tag is created, no existing tag is matched, and nothing on any
  screen sends them yet. A subject containing the separator this column is stored on is refused
  at the request and dropped at the catalogue joins, because such a value reads back as two
  subjects. Both request bodies that write the column now bound the subjects inside it rather
  than only the string they arrive in.

- **The rule for what the repository versions has one home instead of three.** Four walks decide
  which files they are about by reading the ignore file, and three separate copies of that rule
  answered them, one of the three a script rather than a test. They had drifted in three
  directions, each missing a different half: one returned no directory only marker, two refused
  nothing when the parse came back empty, and one raised where the others asserted. All four read
  one module now, which is the union of the three rather than the largest of them, every refusal
  raises rather than asserting so that no consumer can walk an unevaluated tree under an
  interpreter that compiles assertions out, and whether an empty parse is a legitimate input is
  the caller's own answer rather than a default. Nothing about which files a walk reads changes,
  measured over every entry asked both as a file and as a directory.

- **The rule that says what a `.gitignore` this project cannot honour looks like now refuses
  four more forms and stops refusing two files git honours.** A negation was refused by
  containment, so a versioned file with an exclamation mark anywhere in its name,
  `notes!draft.md`, was a hard failure rather than a literal. It is the marker's position that
  is refused now, read before the anchor and directory markers come off, because reading it
  afterwards is the same false refusal from the other side: git reads `/!foo` as an anchored
  literal path, and stripping the anchor moves the marker into first place. Narrowing that
  opened a silent hole in the same move, which is why the backslash class rides with it:
  `\!name` is git's escape for a literal marker, `fnmatch` reads the backslash as an ordinary
  character, and the entry then matches a name git never ignores. A bare `*` is refused too, by
  equality and never by containment: it matches every path component, so it takes every
  population derived from this walk to zero at once, and three of this repository's own twenty
  five entries carry a star. That failure was already loud, in nine arms across four files, so
  what the refusal buys is one message naming the entry instead of four walks each reporting
  that they found nothing. A byte order mark on the file no longer disarms whichever entry is on
  line 1. **And each of those refusals now says which form it refused**, because five of them
  shared one sentence and the likeliest one a contributor meets, a path spelled with
  backslashes, was being told to teach the walk about a form when the answer is a forward slash.
- **Two guards over that walk stopped deriving their own floor from the thing they were
  checking.** The anti vacuity ratchet over the Markdown walk took both sides of its inequality
  from one parse, so an ignore file the walk stopped understanding subtracted the floor away
  with the walk and the comparison held over nothing; the floor now comes from a parse built
  beside the arm rather than by it, selected by what each parsed entry matches rather than by
  how its line is spelled, and driven over fixture trees so that the one shape where the two
  floors differ is observed rather than asserted. And the census over roster counts in prose
  stated the size of its own walk in nine places, none of which anything recomputed. Those
  figures are gone, the readings kept for their history carry their date and the population they
  were taken on, and the claims that are current facts are recomputed by four new arms. One of
  them had already gone wrong: the sentence saying the declaration rule costs no coverage read
  zero, and a stripped document has since gained a roster count.
- **The committed API schema is checked by the suite rather than by a pipeline step.**
  `frontend/openapi.json` is a committed artefact that the frontend tests read as the authority
  on what the API accepts, and the only thing comparing it against a fresh generation ran after
  a push. Of 24 backend job failures over 300 pipelines, 4 were that comparison, and every one
  was a docstring edit in a router or a schema module, because a route's docstring becomes the
  schema description. A local run answers now. The cost is real and is stated at the site: a
  drift is reported after the suite has run rather than in the seconds before it. A generation
  that did not happen is refused as a broken generator rather than reported as a stale schema,
  because the remedy for the two is not the same.
- **A wall clock bound now sits where its own comment says it does.** The test holding the
  catalogue search deadline to its promise was bounded at the lower of the two return times it
  discriminates between while its comment claimed the midpoint, and it went red once on
  scheduler noise by 59ms. The bound is the midpoint now, which still fails the regression it is
  written for and no longer fails on the good case's own overhead. The slack was sized by
  raising the simulated slow source rather than by widening the margin alone, which costs no
  wall clock because that sleep is abandoned whenever the deadline works; the comment records
  what it does cost, that the overrun a partial regression has to reach before being seen moved
  from 2.5x the deadline to 3.5x.
- **The pytest worker count no longer cites a measurement of a different suite.** It carried a
  serial duration, a two worker duration and a test count taken when the suite was a fifth its
  present size. The durations are gone rather than replaced, because a duration is a fact about
  a machine and a worker count: what carries the setting is that this suite drops and recreates
  every table between tests and that two workers were measured using 0.68 cores between them,
  which never depended on how many tests there are.
- **A theme rule that reads a component's class strings now reads past a comment.** The two
  status pill patterns were matched against the raw module, and a comment quoting a declaration
  is a match, so a copy of a pill the app no longer paints would have become the subject of
  every contrast measurement below it while the arm that checks the read still passed. Such a
  comment has to quote the declaration with its key, not name the classes, so nothing in the
  component today was a near miss. The stripping the rule reads through is the parser backed one
  the rest of the test tree shares rather than a matcher of its own, which matters in the other
  direction: a class string carrying a slash and a star is code that reads as a comment opener
  to a text scan, and a text level strip deletes the declarations after it. Latent on this tree,
  so no figure moves. No behaviour changes.
- **A disc no longer leaves this catalogue described as a subject.** The DNB writes a content
  type and a carrier type into a record's subject fields with an authority number on each, and
  this library stores what the record was asserting beside the heading itself. The MARC export
  wrote the heading back out with the vocabulary's plain code in every case, so `CD-ROM` left as
  an ordinary topical heading: a receiving catalogue filed a disc beside a place and a period,
  and the same record is what the public catalogue server hands anybody who asks it. A heading
  the record marked as a content or carrier term now leaves in MARC's genre or form field with
  the code that says which, which is the field and the code the source itself used. A heading in
  a vocabulary that issued no such code keeps its heading and loses the mark, because there is
  nothing to write and inventing one would be a worse answer than an honest gap.
- **A mutation sweep that is asked to stop now takes its suite run down with it, whatever
  asked.** An interrupt already did: the tool installs a handler for it and kills the arm's
  whole process group on the way out. A termination signal and a hangup did not, because
  neither had any handler at all, so the kernel ended the tool wherever it stood, nothing ran
  on the way out, and the suite run it had started carried on holding a worker node's lock and
  a multi gigabyte pod with nobody reading its output. That is the shape of the run that once
  sat at 8.6 GB for 53 minutes. Both now unwind the same way an interrupt does, and a closing
  terminal is the common way the second one arrives. The tool still reports the signal that
  stopped it rather than an exit code of its own, and it prints, on the way in, which stops
  this run answers for and the one command that still ends it instantly, because a stop that is
  answered politely looks for a moment like a stop that was ignored.
- **A sweep started so that it outlives its terminal still does.** A run launched with the
  hangup already ignored, which is what the usual wrappers for a long job over ssh set, keeps
  that ignore rather than having it overridden by the change above. A sweep is a suite run per
  mutant plus one, so the long unattended run is the ordinary one, and killing it at the one
  signal it was told to survive would have been a worse bargain than the orphan the change
  prevents.
- **An export no longer holds the whole shelf in memory, whichever format was asked for.** The
  MARCXML arm was paged already; the CSV and txt arms of the same route resolved every book the
  member could see, plus a reading status for each, and built the whole file as one string
  before answering. They are the two an ordinary account can reach, where MARCXML is offered
  only in library mode, and the CSV arm carries the description column, so they were the worse
  two. All three now walk the shelf a page at a time and write one chunk a page, so the peak is
  a page whatever the shelf holds. **The CSV and text files come out in catalogued order rather
  than title order**, which is what paging costs: a title is a key an edit can move, so a walk
  resuming on one drops a book silently, and a spreadsheet sorts a column back in one click.
- **A username typed at the login screen could write a line of its own into the server log.**
  The two LDAP failure paths interpolated it unescaped, and the traceback beside one of them
  carried it a second way. Both are escaped now, and the unreachable directory case is logged
  without its traceback, so nothing the caller sent can reach the log unescaped. The field's
  missing pattern, which is where the report started, is refused rather than restored: measured
  against the validator this application runs it accepts a carriage return and a NUL, so it was
  never the control it looked like, and adding it would refuse stored names the sign in route
  has to match. `docs/decisions.md` carries the measurement.
- **The reading status pill colours are a table the theme rule reads, not text it matches.**
  They now sit beside their two siblings in the shared page types module and are exported, and
  the contrast measurements import that table instead of scanning the card's source for class
  strings. The binding is a `Record` over the status type, so a status added with no colour, or
  a colour renamed out from under the rule, is a type error rather than a measurement that
  quietly moves to the wrong subject. Every evasion the text reading route had to be defended
  against goes with it. No colour changes.
- **A recovery phrase committed anywhere in the tree now fails a build.** A phrase is the key,
  and it carries no prefix, no header and no label, so a general purpose secret scanner cannot
  tell one from a sentence. The new check reads the wordlists the application already depends
  on and asks for the standard's own checksum, and it separates a phrase from prose by what
  stands **between** the words rather than by the words themselves, because a quarter of the
  ordinary English in this repository is wordlist words and a run of them that happens to
  checksum is the expected result rather than a surprise. It runs twice: in the test suite over
  every versioned file, and again over the published tree, where the same rule is set narrower
  because a refusal there would block a release.

- **The duplicates page no longer holds the whole library to tell you it found nothing.** Finding
  duplicates needs the whole catalogue, because a page of it cannot be grouped on its own, but the route
  was loading every visible book as a full record and serialising every duplicate through the same path
  the book listing uses, so a library with no duplicates paid all of that for an empty answer on every
  visit. It reads nine columns per book in one query now and serialises nothing: an entry carries the
  cover, the title, the format, the publisher, the year and the ISBN, which is what the card shows.
  **The answer is capped and says what it left out**, up to two hundred books across whole groups, never
  a group cut in half, with the number of groups found beside them, so a library where an import ran
  twice is told the size of what happened instead of being handed it. **And a group larger than one
  merge can take now works**: a merge accepts twenty entries, a group could be any size, and every
  button on such a card was a guaranteed refusal, so a group is shown with at most the twenty a merge
  accepts and says how many more there are. **The card names the format**, which is the case the feature
  exists for: a hardback and a paperback are one book and two ISBNs, and the line under the title used
  to leave that out.
- **A mutation sweep that is killed outright now takes its suite run down with it.** The dispositions it
  grew last month cover every stop that lets Python run, and cover none of the ones that do not: an
  outright kill, a segfault, or the kernel's out of memory killer left the suite run going with nobody
  waiting on the result. A healthy run left that way finished by itself and then tidied up, releasing
  the node lock, its pod and its working copy after one run's duration. What never cleared is the
  conjunction, a sweep stopped that way **and** a run that has hung, which nothing in the harness could
  reach: the orphan reaper spares any pod whose creating process is still alive, and a hung run's
  process is alive. The kernel is now told, at the run's own spawn, to kill it when the sweep dies,
  which is the one mechanism that needs no code to survive. Measured against the real spawn: a kill
  landing half a second into a run left 40 of 40 runs going before and 0 of 40 after, and a stop swept
  across the spawn itself left 12 of 120 and then none. It **adds to** the existing escalation rather
  than replacing it, since the kernel signals one process and a grandchild that ignores the stop still
  needs the group kill. The price is that the run cannot tidy up on the way out, so its pod waits for
  the next run's reaper pass and its working copy for the next run's sweep on that node, both of which
  run at the start of every suite run. Where the kernel offers no such mechanism the sweep refuses to
  start rather than running a layer short and saying nothing, and its own banner no longer offers the
  outright kill as the immediate out without saying what that costs.
- **A suite run now clears the working copies that killed runs left on the node.** Each run unpacks the
  repository into a directory of its own on a disk the node keeps between runs, and removes it on the
  way out; the stops that skip that cleanup are the ones that happen, a tool timeout, the out of memory
  killer and an outright kill, and nothing had ever looked at that disk, so those copies stayed for
  good. Measured on `builder` on 2026-09-29: **11 abandoned copies holding 1.6 GB, the oldest a month
  old**, beside one live copy at 27 MB. Every run now lists what is there, asks the cluster which of
  those runs still holds a pod, and removes only the rest. Three things fall outside it: the one shared
  copy from before per run copies existed, at a name the listing does not match; a pod the cluster is
  still taking down, which goes on claiming its copy; and a run in another namespace, since the listing
  covers one while the disk is per node. Above all, a run only gets this far once its own pod is
  running, so the node whose disk is already full is the one node this never reaches: it bounds the
  ordinary pile, and a disk alarm on the node is what covers the case it is named for.
- **A directory identity whose name is wider than the column no longer writes a row.** The name a
  directory returns went straight into `users.username`, which is a sized text column SQLite does not
  enforce, so a deployment pointing its username attribute at a distinguished name wrote a row at
  whatever width the directory sent and logged it at that size, once per account. The LDAP door now
  meets a check that refuses such a name and fails the sign in; the proxy door already refused one, and
  the same check is now its backstop. **Refused rather than shortened**, because the match that finds an
  existing member is on the username and it is unique: two identities sharing a fifty character prefix
  would have landed on one row, and the second person to sign in would have inherited the first's books,
  loans and notes, with no error anywhere. The refusal is at WARNING and names both the width and the
  name, because it is a lockout somebody has to go and fix. Every log line that could name an unbounded
  username now bounds it, including the refusal a proxy header reaches without authenticating, which is
  the only one of them an unauthenticated caller can provoke.
- **In a directory mode, a member whose stored username is already wider than the column can no longer
  sign in**, and will see an ordinary failed login until an operator renames the row. The check is
  applied before the member is looked up, so it refuses a leftover row of the 2026-08-18 class and a
  legitimate long directory name by one mechanism. There is no endpoint that renames an account, so the
  remedy is the database row. **In local mode nothing changes**: that door does not go through the
  check, so the same row signs in and is still served in full.
- **A commit subject can no longer carry an internal name onto the public mirror.** The snapshot
  published on every push to the default branch copies the internal commit subject verbatim, and nothing
  read it: six of this repository's 1,877 subjects hold a string the publish gate refuses in any
  published file, five of them on the default branch's own first parent line. The publish now stops on
  one rather than substituting a safe sentence, because substituting would rewrite what the public
  history says. Nothing is lost by stopping: the mirror is a snapshot rather than a replay, so the next
  commit publishes a tree carrying the blocked one, and the refusal says so. **The commit identity and
  the branch name are scanned too**, since the author and the address are written into the commit object
  and into the annotated tag's tagger and the branch is the ref that is pushed, and all three are
  configured through the same environment prefix as the credential, which is where an internal hostname
  would be typed. All three defaults measure clean, so the scan refuses nothing today and covers the
  next edit.
- **Every job that reads the tree about to be published now blocks the publish, or records why it does
  not.** The image push waited for neither scan over that tree: both could still be running, or already
  red, while the image built from it was promoted. It waits for both now. The rule behind it is derived
  from the artefact graph rather than from a list of job names, so a scan added later is covered by
  existing rather than by somebody remembering to wire it in.

- **A tag invented against a book you cannot see is no longer in your vocabulary.**
  `GET /api/books/tags` scoped its `book_count` through the shelf and served every row
  unscoped, so a tag minted off a private book, by a CSV import or by creating one and
  attaching it, reached every member on their next page load with a count of zero. The list
  now answers with the seeded vocabulary plus the tags on books the caller can see. Attaching
  a tag by an id you may not see, singly or in bulk, answers the same 404 an unused id
  answers: attaching a guessed id to a book you own used to return that book with the tag's
  name on it. **Not closed, and stated rather than implied**: tag names are globally unique
  and creating one answers a name that already exists with the existing tag, so guessing a
  **name** still confirms a tag exists, and a tag no book carries is attachable by id, so
  guessing the **id** of such a tag confirms its name too. **And one thing this breaks, which
  is a regression and not a narrowing**: typing a tag name that collides with one you cannot
  see answers with that tag, as a collision always has, and putting it on a book then fails
  with nothing on screen to say why. On the scan form the book is still saved and the tag is
  dropped from the selection with no message, so the name is unusable from the picker. A CSV
  import still does all of it and is not limited the same way, matching names against the
  whole vocabulary under a cap that limits new tags rather than matched ones, so nothing is
  protected by the refusal. The repair is a route that attaches a tag by name, which is not in
  this release.
- **The tag delete confirmation says "every book" instead of a number.** The number it carried
  was the reader's own count and the delete is library wide, so it understated the action by
  exactly the books the reader cannot see. The custom field confirmation already said "every
  book" for the same reason.
- **A recovery phrase in a commit message can no longer reach the public mirror, and the
  message is built once instead of twice.** Everything the mirror push sends that is not the
  exported tree, the commit subject, its body and the tag name, is derived in the job that
  builds that tree and carried to the push as one artefact. The scan that already reads the
  tree reads the same bytes, and the job that pushes derives nothing at all. Before this the
  subject was recomputed at the point of sending, in an image with no Python and no wordlists,
  so no arm had ever read one: a phrase pasted into a commit subject published, and the mirror
  does not unpublish. The scan of the exported tree is unchanged.
- **The recovery phrase scan could not see a Turkish phrase, and missed most Russian ones.** It
  asked the mnemonic library whether a run of words checksums, and that library folds the
  phrase to a decomposed form before looking each word up in a list holding the language's own
  spelling. Where the two differ the lookup fails and the phrase reads as invalid: **649 of
  Turkish's 2,048 words move under that fold and 276 of Russian's**, so a real 24 word Turkish
  phrase was read correctly about one time in ten thousand. The scan computes the checksum
  itself now, off the same lists. Measured in both directions before it was changed: over
  12,000 phrases the library itself wrote, twelve languages at all five lengths, the old rule
  missed 1,900 and the new one misses none; over 48,000 drawn sequences the new one refuses
  nothing the old one accepted. The scanned tree is clean either way.
- **The release gate in front of the mirror stopped installing the development toolchain.** The
  job that scans the exported tree for a recovery phrase was materialising the test runner, the
  type checker, the linter and four more, none of which it imports: 112 packages against 43,
  and 226.4 MB installed against 83.2 MB.
- **A release that lost its tag on the way to the mirror published untagged and said so in one
  line of a job log.** The message the push sends carries three parts, and whether to tag was
  read from one of them being absent. An absent file is also what a lost artefact looks like,
  so a tag pipeline that lost that part published the release commit, never tagged the public
  mirror, and succeeded. The message now always carries a third part saying which kind of
  publish it is, and a push that cannot tell refuses. The cost of refusing is one deferred
  release; the cost of guessing was a release the mirror has no tag for.
- **A backend or Postgres suite that produced no test report no longer passes quietly.** Both
  jobs declare a report and neither proved it had written one, which the report collector only
  warns about. The frontend job has asserted this since a replaced reporter lost a whole
  suite's record with every job green.
- **A check attributed to a job that does not exist is now refused.** A colon qualified name
  whose first segment opens a pipeline key must name a job or template the pipeline has, a
  script the frontend manifest declares, or a job the file itself defines while also importing
  the pipeline reader. The defect that bought it was live in five places. A name belonging to
  another project's pipeline is refused too, and the failure message says how to write one so
  it is not read as ours.
- **An accepted command in a published document now carries which authority proved it**: a job
  step names it, no job step names it but the tree runs it, or nothing invokes it and it is
  accepted on its declaration. The set that no job step runs is pinned with a reason per
  member, so a new member fails by name and a member that becomes a job step fails too.
- **A comment inside a fenced code block is no longer read as a command offer, and a `#` inside
  a quoted string is no longer read as a comment.** The repair the failure message recommends,
  rewriting an offer as a mention, did not work inside a fence before this; and reading every
  `#` as a comment hid every command written after a quoted one.
- **A command written in a document now ends at a closing quote**, as it already ended at a
  closing backtick, so a real command quoted inside another is offered without the quote riding
  on its last token.
- **The pipeline reader now refuses a value naming content written elsewhere in every position
  it hands a value back from**, rather than in the positions somebody listed. Listing them was
  wrong twice: once for a list item, and then for a mapping key inside a list item, which is
  where the file actually writes them.
- **What the pipeline runs, and in which job, is one asserted list rather than a sentence.**
  Each row is checked against the pipeline, so deleting a step reds by name.
- **A book file's own subject words reach the book, and you can take them off before it is
  written.** Four of the five file readers were already parsing a subject out of the file and
  throwing it away, because the record they all answer had no field for one: `dc:subject` in an
  EPUB, `<genre>` in a FictionBook, record 105 in a Kindle file, `Genre` in a comic archive.
  They now reach `books.categories`, the same column a catalogue lookup fills. A PDF still
  states none, deliberately: that format's `Subject` key is the description and is already read
  as one. **The subjects show on the queue row before anything is written, with a cross on
  each.** Nothing in that queue is saved until "Add all", and no route clears that column
  afterwards: enriching a book replaces the list and never empties it, so the only way to take
  a subject off a book that already has one is to remove the book. That is the reason the
  control is there rather than on the book's own page, and the pick panel now says so before
  the press that starts it, in both catalogues. **What the browser refuses before it sends**:
  the column stores its subjects joined on a semicolon, so the endpoint refuses an entry
  containing one, and it refuses the whole book rather than the entry, which would have cost
  somebody the book over one subject reading `Juvenile Fiction; General` in their file. Such an
  entry is dropped now, never split and never failed. So is an empty one, one wider than the
  column holds, and a repeat of one already kept; and the count stops at what one request may
  carry, counting what was kept rather than what the file offered, so entries the endpoint
  would refuse cannot hide good subjects behind them.
- **A test that hangs now fails as a named test, and a run that quietly lost tests fails too.**
  A hanging test used to end the whole job with nothing naming it: measured on 2026-09-26, a
  worker parked nine minutes with no verdict and nothing in the repository bounded the wait.
  Every test is now bounded, the bound fails that one test by name and leaves its worker alive
  so the rest of the run still reports, and one worker death can no longer become nine.
  Underneath all of it the session reconciles itself: it compares the tests it collected
  against the ones that produced a report and refuses a short run, naming what went missing.
  That half is what covers everything a per test bound cannot reach, which is a worker that
  dies for any other reason, a truncated session, and a report that never arrived. Measured
  with one test killing its worker mid file: at the parallel runner's default restart limit,
  ten workers were consumed, the same test was reported failed ten times, the report carried 35
  entries for 31 collected tests and five tests never ran; with restarts off, fifteen tests
  disappeared. Neither shape said anything before this.
- **What the catalogue protocol can be made to send is now measured in bytes rather than in
  records, and the test that said so was checking a number it had been given.** The server caps
  a response at fifty records and the comment beside that cap said a record had no size anybody
  could have derived, because the book description is a column with no length limit. That was
  wrong on the day it was written: every write through the application bounds a description to
  ten thousand characters, and only a restore from a backup goes past it. The test standing
  behind the cap built its page from a description typed into the test rather than read off
  that bound, so it measured a page a thirtieth of the widest one a legitimate write can
  produce, and the record count could have risen by 64% without it noticing. It now builds
  every field at the width the application actually allows, in three different characters
  because a character limit is not a byte limit, and with one credited author and with two
  hundred and fifty, because no length says how many fields a record has. The figure it holds
  is the page itself with nothing rounded off, so widening any field, adding one to the record,
  or raising the page size fails a test rather than quietly changing what a stranger can ask
  this server for, and a second test watches the record's fields by their MARC tags, so a field
  added to the record is named whether or not it moves the size. The same slack was found in
  the sibling test for the authenticated export page and is closed the same way. **No record
  changes shape**: nothing about what the server sends is different, only what is known and
  asserted about it.
- **The export and the backup now declare what they actually send.** `GET /api/books/export`
  declares `text/csv`, `text/plain` and `application/marcxml+xml`, `GET /api/backup` declares
  `application/zip`, and both cover routes declare the three image types they serve. Every one
  of them declared `application/json` with an empty schema before, so the published document,
  the generated client and anything validating against it were wrong about all four. Both
  downloads also declare the `Content-Disposition` they send.
- **The browser asks for the types a download can actually be.** Its `Accept` header named a
  JSON export, which does not exist, and a generic byte stream, which nothing sends, while
  omitting two of the three export formats. It is now pinned against the committed schema
  rather than maintained by hand.
- **The export and the backup are rate limited**, five and three a minute per account. The
  refusal carries `Retry-After`. **The limit bounds how often each is started and neither how
  large the result is nor how many run at once**, and the archive download has no size bound at
  all; both are written at the routes.
- **A refused export says so.** The navigation bar read neither the error nor the pending flag
  from the hook behind its export menu, so a refusal of any kind, including the one added here,
  was a button that silently stopped working.
- **A shelf name out of somebody's CSV can no longer publish a tag they were never shown.**
  Importing a file matched each tag name against every tag in the library with no viewer in the
  question, and then **put it on the book**. Where that name belonged to a tag whose only books
  are another member's private ones, the import attached it to a book that is public by default,
  which counted it for every member and so listed it to all of them, permanently and with no way
  for a member to undo it; on a library publishing its catalogue it reached a reader with no
  account. One rule now decides who a matched tag may be handed to, and both places that resolve
  a name from a member ask it: the import and the new endpoint below. A name the member may not
  use is left off, and the result says how many names did not go on a book without saying which
  of the four reasons applied to each, because separating them out would answer the question the
  refusal exists to narrow. The matching itself is unchanged and deliberately so: narrowing it
  would make an invisible name miss, and the insert that follows a miss is the one that used to
  take a whole upload down with it.
- **Typing a tag name on a book is one request, and it can no longer fail after appearing to
  succeed.** `POST /api/books/{book_id}/tags` takes a name and answers with the book. It used to
  be two requests, one to invent the tag and one to attach it by id, and the second refused a
  name that collided with a tag on a book the reader cannot see: the member typed a word, was
  told the tag had been created, and then saw "Tag not found". On the scan form that refusal was
  swallowed and the chip disappeared with it. The endpoint answers the same status whether the
  tag was invented or already existed, so nothing in the answer reports whether a name was
  already taken.
- **A cancelled scan no longer leaves a tag behind.** Typing a tag name into the scan form asked
  the server to invent the tag straight away, and that row was written whether or not the book
  was ever saved. It stayed in the library carried by no book, invisible in the tag list,
  holding its name against every future use of it, and removable only by an admin. The form now
  holds the name until the book is saved and applies it then, so cancelling asks the server for
  nothing at all.
- **A collection's name is no longer served to members who can see nothing in it, and filing a
  book into a guessed one no longer works.** The list handed every member every collection in
  the library, so the name of a shelf holding only somebody's private books was the evidence
  that those books exist, and naming its id at a write then succeeded and answered with the
  name. A collection is now listed, renameable and fileable when a book you can see is in it,
  when a book you can see in the trash is, or when no book at all is. An empty one is listed for
  everybody, which is what keeps a shelf you just made on the page you made it on, and it means
  a count of 0 says the shelf is empty rather than possibly hiding books. A collection hidden
  while it holds one book you cannot see comes back once that book is destroyed. Two things are
  unchanged and said out loud rather than implied: typing a name that is already taken still
  tells you it is taken, and the ids are still consecutive.
- **Known limitation: an empty collection can be taken off your list by somebody else.** Because
  an empty one is listed for everybody, any member can file a book you cannot see into it, and
  it then stops being listed, renameable or fileable for you and for its maker. Typing the name
  again still answers with the row, and filing into that row then fails as an unknown id does.
  Clearing it needs an admin, and the only thing an admin can do is delete the collection.
- **The document now says that a cover can be fetched in pieces, and what arrives when it is.**
  Both cover routes have honoured a `Range` header since the day they existed, because the
  response they build does it for them, and they have advertised that in a header on every
  reply. The published document said they answer 200 only, and the TypeScript client is
  generated from that document. It now declares the partial answer too, including the multipart
  envelope that arrives when a caller asks for two pieces at once, which is a different media
  type from the one a single piece arrives under. The malformed and unsatisfiable range refusals
  stay undeclared, because this document declares no refusal anywhere and two published route
  descriptions argue from that.
- **A book's subjects can be removed.** Three things wrote that column and nothing removed it:
  adding the book, filling a gap from a catalogue, and absorbing a duplicate. Even an enrichment
  asked to overwrite could only replace it with another catalogue's list, never empty it, so the
  only removal in the product was deleting the book. The column is served to a reader with no
  account whenever a book is public, and two ordinary acts carry a subject across that boundary:
  making a private book public, and folding a private row into a public one. Editing a book now
  takes a subject list, and an empty one clears it. **The browser cannot do this yet**: the API
  takes it and the edit form has no control for it.
- **A subject that reaches the column is now the server's own answer about the file, and two
  suites hold it there.** The browser tidies a subject before it sends it and the server tidies
  it again on the way in, by two rules that are deliberately not the same: the browser collapses
  whitespace and trims, the server does that and deletes the control characters that have
  nothing to show. What has to hold between them is that the browser never changes the server's
  answer, and nothing held it. A browser rule one character wider than the server's does not let
  a bad value through, it stores a subject the file never stated. That equality is now a shared
  fixture set both suites read, with each case carrying the input and both implementations'
  answers, so the two arms lock each other and a case cannot be edited to make a failure go
  away. The semicolon that may not appear inside a stored subject rides in the same file: it was
  a hand written literal in the browser and a constant on the server, pinned by nothing.
- Corrected two published statements about how a title search row is scored. A MARC, Dublin Core
  or MODS search row carries the identifier off its own record and a cover derived from it,
  where the documentation said it carried neither.
- **The Python that builds, scans and publishes this repository is now linted and type checked
  like the rest of it, and one hole it left open is closed.** Sixteen tracked Python files, nine
  and a half thousand lines including the secret scanner, the mutation harness and the gate that
  decides an unattended release, were outside the linter, outside the type check and outside the
  compile walk, because all three are anchored to the application's own directory. They are
  inside all three now. Nothing was repaired to get there: every rule firing on the day the
  tools went on is recorded with the count it stood at, in a list a test re-derives from the
  linter on every run, so an entry cannot outlive the findings that justified it. What the tools
  would **not** have caught is recorded beside them: seven defect classes were planted in the
  outbound scanner and three went past both, all three the polarity of a refusal.
- **The outbound scanner now fails when it scans nothing.** Its refusal to report a tree clean
  when it has read almost no files was tested thoroughly and its entry point was tested not at
  all, so replacing that refusal with a null left every check green while the scan ran over an
  empty export and exited 0, one rung before a push to a mirror that does not unpublish.
  Inverting the refusal was green the same way. Four arms now drive the entry point itself.
- **A MARC record that prints its ISBN qualifier inside the subfield now yields the ISBN.**
  `9783161484100 (pbk.)` is the spelling every catalogue used before subfield `$q` existed,
  and it is the one a file another library hands over carries, where the ISBN is the
  importer's primary match key. The same parenthesis now counts as qualification, so a cross
  reference to another edition written that way cannot be taken as the record's own
  identifier, and an entry that qualifies nothing but states no number cannot outrank one
  that does.
- **A catalogue name whose surname is a French role word no longer loses the surname.**
  `Autrice, A A.` flips to `A A. Autrice`, and reading that form back, as an export and
  import round trip does, took the manufactured full stop for the one a catalogue puts in
  front of a role designation and returned `A A`. Silently: nothing said the surname had
  gone.
- **A custom field's name no longer reaches a member who can see nothing it was filled in
  on.** The list of household defined fields was the whole table to everybody, so a field
  filled in only on books the viewer cannot see published both its existence and whatever a
  member chose to call it to the rest of the library. A definition is listed now when a book
  the viewer can see holds a value in it, when a book in their trash does, or when no book
  holds one at all, so a field just defined and not yet filled in is still listed to
  everybody, its author included. The doors that take a field id agree with that list by
  construction rather than by a second rule: renaming a field the caller may not be told
  about, or writing a value into one, answers the same 404 an id that does not exist already
  answered, and the refusal when a name is taken no longer says which name it clashed with.
  Deleting a field is unchanged and stays an admin's. What a scoped list newly tells a member,
  and the two doors no wording closes, are written down in `docs/security.md`.
- **Renaming a custom field is recorded.** Renaming relabels content other members typed, on
  books the renamer cannot see, and it was the only one of the three verbs leaving no trace,
  where deleting a field logs and is an admin's. The rename now logs the account and both
  names, whoever renames: the entry below narrows who may, and the log line says who did.
- **The rules that walk the frontend test tree now read one corpus too, and its allowlist is
  itself held.** The source half of this landed first and left the test half with a pattern
  per rule, which is the same disarming cost one tree over. Both halves now name which files
  may hold such a pattern, and each permitted file's patterns are pinned whole, exclusions
  included: an exclusion reaches no tree, so a rule that only asks where a pattern lands
  never sees a narrowing arrive. A narrowing applied after the sweep rather than inside it
  is still possible where no document cites a file in the directory hidden, which is written
  down at the rule rather than left to be found. Internal: no behaviour changes.
- **Every rule that walks the frontend source reads one corpus, and narrowing it is refused
  rather than obeyed.** Each tree wide rule carried its own file pattern, so disarming one
  cost a single line in the file of whoever wanted that rule green, and the rule went on
  reporting nothing with a real violation live. Measured twice over this tree: cut to one
  extension the corpus loses every card and the rendering half of every page folder while
  keeping enough files to clear any plausible floor, and narrowed by directory it keeps both
  extensions and every exempted file and drops every page. The patterns live in one module
  now, which holds four enumerations of the tree against each other and against two stated
  lists, and refuses to hand over a corpus that is not the tree. Internal: no behaviour
  changes.
- **A reorganisation of the MARC21 field readers left their old names in prose that
  publishes, and a reader cannot tell a name is gone.** Every surviving stale name is
  repaired, across three documents, five backend modules, five test files and a migration,
  and a new guard refuses a backticked `module.member` naming a member that module does not
  have. The guard covers the qualified spelling only, and that bound is measured rather than
  cautious: over the published tree a rule over bare private names reports names nothing
  here defines, and reading them finds most are correct prose, third party internals, local
  variables and names deliberately recorded as gone, so an unqualified rule would refuse by
  accident. The escape for a name a document keeps on purpose is to drop the backticks.
- **Every date and time this library shows is now the time where you are.** The server keeps
  its clock in UTC and used to hand a browser a timestamp with no zone on it, so a book added
  at noon UTC read as noon wherever the reader was sitting: an hour or two out across most of
  Europe, and most of a working day out across the Pacific. Near midnight it showed the wrong
  day. Timestamps now say which zone they are in, and the browser renders them in yours.
- **A loan is due at the end of the day you picked, where you are.** A deadline was sent as a
  bare clock time and read as UTC, so a book due on the fifth was due just after midnight on
  the sixth in Berlin and in the late afternoon of the fifth in California, which is where it
  went overdue while the day it was due still had hours left in it. The deadline now carries
  the zone, so it is the end of your own day and the date shown back is the date you chose.
  **Deadlines set before this are left as they were**: nothing recorded which zone each was
  set in, so there is nothing to convert them from, and one near midnight may read as the
  neighbouring day.
- **A custom field now records the member who defined it.** Two things follow from the one
  column. The definer is told their field exists even when the only book carrying a value in
  it is one they cannot see, where before a member could be shut out of a field they had
  named themselves. And renaming is now theirs: any member could relabel the whole library's
  vocabulary, on books they cannot see and with no undo, where deleting a field has always
  been an admin's. An admin may still rename any field they can see, so a name whose author
  is unreachable can be repaired. **A field that existed before this release records no
  author and stays renamable by anybody**, which is every field in your library today: there
  is nobody to prefer, and refusing the rename would have taken the verb away from a whole
  existing vocabulary on the morning of the upgrade.
- **A Postgres connection can now verify the server, and a connection that quietly gave up on
  TLS says so.** The driver was asked for no TLS context at all, which meant it offered an
  upgrade, verified neither the certificate nor the hostname when one was accepted, and
  carried on in the clear with nothing raised when the server declined. Nothing in
  `DATABASE_URL` could turn any of it on: an `sslmode` written into the query string reaches
  the driver, which has no such parameter and fails on the first connection, so a deployment
  spelling it there finds out rather than believing it took. `DATABASE_SSL_MODE` now takes
  libpq's own names, `disable`, `prefer`, `require`, `verify-ca` and `verify-full`, and
  `DATABASE_SSL_ROOT_CERT` points at the CA the verifying two check against. The default is
  `prefer`, which is exactly what this connection already did, so no deployment's behaviour
  moves; what changes is that a declined upgrade is a warning in the log naming the modes
  that would refuse it. SQLite deployments are untouched, and either variable set beside a
  URL that is not Postgres is a startup failure rather than a line nothing reads.

## v0.17.3

_2026-10-09_

**Fixed: a known security problem in a component this app depends on.** Released automatically and carrying nothing else, because a fix was published for brace-expansion, fast-uri, pyjwt, serialize-javascript, source-map-js.

- GHSA-QHR7-859C-M2P7 (high) in brace-expansion
- GHSA-6J4F-FJ2G-MC7P (high) in brace-expansion
- GHSA-Q2HR-2G5M-VWHR (medium) in brace-expansion
- GHSA-HRR3-GC8F-F4QJ (medium) in fast-uri
- GHSA-GFHX-HW2G-V5HG (low) in serialize-javascript
- GHSA-68FV-2MGG-JV7Q (high) in source-map-js
- CVE-2026-101918 (medium) in pyjwt
- CVE-2026-102275 (high) in pyjwt

## v0.17.2

_2026-09-17_

- **The pipeline's Socket preflight asks whether the host answered**, rather than what it
  answered. It exits non zero on any HTTP error status, and the bare root of the scanner's
  API answers this cluster with a redirect or a 403 depending on where the question is asked
  from, so a probe about reachability reported a reachable host as blocked. The answer is
  captured rather than piped, because the runner's shell runs with `pipefail` and a pipe
  reports the reading command's status whatever the search found. The scanner is untouched;
  the probe in front of it was wrong.

**`v0.17.0` and `v0.17.1` carry the same contents and published nothing**: both pipelines
stopped at that preflight, the second because the first fix was piped and the runner's shell
runs with `pipefail`. No image and no GitHub tag was ever produced for either. The tags stay
because tags here are protected, and this is the release that shipped.

## v0.17.0

_2026-09-17_

Mostly an architecture review and what it turned up, so most of what follows is internal and
says so. What a member or an operator does see: Postgres can hold the library, a shelf
exported and imported back keeps its ratings and read dates, and two exports stopped letting
a value write something the file did not mean. The internal entries are here rather than left
out because a changelog that records only features is one nobody trusts about the rest.

- **A book on the loans page no longer reports itself unread.** Every loan carried a copy of
  the book, and on two of the three loan routes that copy said the reading status was unread,
  the copy count was one and nobody wanted to discuss it, whoever was asking and whatever the
  truth was. It said so because those fields were filled in with defaults by a type that could
  not compute them, and a default validates, so nothing anywhere went wrong. A loan now carries
  the book's own facts and none that depend on who is looking. The loans page also got faster:
  a page of ten costs seven database statements where it cost twelve.
- **A restored archive can no longer take a page down.** A book's format, condition and
  lending willingness are stored as plain text, so an archive written by an older version could
  hold a value this one does not know. Reading one used to fail the whole listing rather than
  the one book; it now reads as blank and says so in the log. **The archive keeps the original
  value either way**, so nothing is lost by backing up and restoring.
- **The login background image is checked the way a book cover already was.** A file that is a
  link pointing out of the covers directory is no longer served.
- **Cover files have one owner.** `backend/cover_store.py` is now the only module that knows
  where covers live, what they are called, and which of two writers applies: one sweeps the
  other formats of a book and one must not, and picking the wrong one used to be a one word
  edit at any of five call sites.
- **The rules about what a bibliographic value means live in one module.**
  `backend/bibliographic.py` holds what every catalogue decoder reads whatever serialisation
  answered: the language table, the extent to page count reader, the punctuation strip, the
  not a book test. They were private to the catalogue chain, which meant the MARC file reader
  had to reach past its wall.
- **The catalogue sources publish their decoders.** A record can be decoded from a file with
  no catalogue asked, which is what a test needs and what an import path may want later. A
  Library of Congress or BnF record now carries the label the caller asked for rather than one
  the reader spelled itself.
- **The library page's filter hook is one door again.** Five writers had grown back around it,
  one per filter facet. Picking a tag, a heading or a Dewey division now builds its change the
  same way, through a pure function tested without a browser.
- **The feature flags the interface reads have one owner.** Five call sites configured the
  same request and three of them disagreed about whether to retry it, so a failure was retried
  on two pages and not on the rest, and which page you opened first decided it for the others.
- **A catalogue can no longer hand this library a cover that pretends to be its own upload.**
  A cover a member uploads is served from this app and outranks anything a catalogue offers,
  which is what keeps an enrichment run from undoing somebody's own work. A remote record
  could answer with a URL shaped like one of those files, and from then on every automated
  correction stood aside from it: only editing the book by hand undid it. An outside
  source's cover is refused now wherever it arrives from.
- **The rule "an uploaded cover wins" is asked in one place.** The enrichment writer answered
  it itself rather than asking, so the two could have disagreed. Nothing a member sees
  changes today.
- **A store identifier's value rule has one home.** What an ASIN or a Google volume id has to
  look like was spelled in two modules and kept in step by tests that read each other's source
  text; it now lives beside the scheme whose property it is, and each reader's own test sweeps
  that reader against it in both directions.
- **The wallpaper module's door is narrower by eight names**, each of which nothing outside the
  module imported. The eleven its geometry test reaches stay, and `docs/decisions.md` now
  records why with the measurement that bought them.
- **A currency code that was a spreadsheet formula reached the CSV export live.** `Purchase
  Currency` was the one member supplied text column that skipped the formula escape. Its
  validator asks for three characters and upper cases them, which `=A1` answers, so nothing
  between the payload and the file refused a formula. The comment above the block counted four
  exempt cells where there were eight, and justified them by naming six columns, which is how
  it hid. **Every cell of that export is escaped now, with no exemptions**: a restored archive
  is inserted through Core, which coerces dates and nothing else, so SQLite will hold a formula
  in an integer column and read it back as one.
- **A catalogue order name flip edited cells it had refused to flip.** A cell with none or more
  than one comma is meant to be left alone; the noise strip ran before the commas were counted
  and took the terminal full stop off `Doubleday & Co.` and `Simon & Schuster, New York, Inc.`
  on the way through. The rule has one implementation now.
- **A shelf exported and imported back lost every rating and every read date.** The importer has
  always mapped both columns and the export did not write them. It writes twenty two columns
  now, four of them new: `Rating`, `Date Read`, `Pages` and `ISBN13`.
- **The statistics and the reading history no longer call a SQLite only function** to build
  their month buckets, so those two queries are engine independent.
- **The cover store's own URL has a name.** The sign in background's URL was built by hand in
  the settings router, which was the cover prefix spelled a third and fourth time, and the
  house rule that only one module decides where a cover lives exempted those two lines with a
  count. The exemption is gone with them.
- **One module answers how long is left of a deadline.** It was a private helper in two
  modules and the same subtraction inline in two more. Every signature, every budget and every
  expiry class stays where it was; what moved is the arithmetic and the choice of clock.
- **The three values every outbound catalogue request needs are one resolved value.** The
  provider list, the Google Books key and the per source logins used to be assembled by hand
  before each call at six handlers, and four of those also guarded the key with a switch the
  roster already requires: one question answered by two mechanisms, with a paragraph per site
  saying which one covered it.
- **The Google Books key reaches a metered catalogue door and no other.** It used to go to
  every bespoke one, so a catalogue added to that table would have received this deployment's
  key by arriving. Nothing in force changes today: the other bespoke door is Open Library,
  whose adapter discards it.
- A backfill from store identifiers reads one settings row fewer per request, measured at 12
  SELECTs a batch against 13.
- **Postgres can create the schema, which it could not before.** The migration chain stopped
  at its eighth revision, and ten revisions and fourteen CHECK constraints were written in
  SQLite's own SQL. Each now carries a spelling per engine, the SQLite one unchanged and any
  third engine refused where it is rendered. Two partial unique indexes that silently became
  plain ones on Postgres, so a book could be lent exactly once ever and a second copy of a
  title was refused, carry both dialects' clauses now. **SQLite remains the primary target and
  what the whole suite runs on**, and parts of the suite assert SQLite behaviour and do not
  run elsewhere.
- A Postgres job in the pipeline that creates the schema on a real server, finishes a database
  left half migrated, and runs the engine aware part of the suite against the result,
  including a corpus of every recorded hostile value attempted as a raw insert.
- **The Postgres driver is in the image**, so pointing `DATABASE_URL` at a server installs
  nothing. Spell it `postgresql+pg8000://user:password@host/endpaper`: a bare
  `postgresql://` asks for psycopg2, which needs libpq and a compiler and is not there.
  `pg8000` is pure Python, which is what makes it affordable on an Alpine image: about 2.4 MB
  installed across five packages. **That connection is not certificate checked** and drops to
  cleartext silently if the server declines TLS, which no `DATABASE_URL` can change, so the
  README and the Docker Hub page now say to keep the server on a network you trust.
- **A book description could forge a line in the plain text export**, because the value was
  interpolated whole into a format whose records are lines. A forged line beginning `=` was
  then run by a spreadsheet's text import. Every value is written on one line now: a
  description with a line break reads as one paragraph in that format, which is what it
  looked like already, since nothing indents or quotes a continuation.
- **Whether a book is still out is one question with one answer.** It was the same filter at
  nine sites in five modules, each of which also had to know the naive UTC frame, the Shelf
  rooted join and a six line eager load block.

## v0.16.1

_2026-09-12_

- **The Z39.50 client library is YAZ 5.38.0**, from 5.37.3. Upstream tightened the decoding
  of incoming packages and HTTP chunked messages, fixed integer overflow in its number
  parsers, and lowered the largest message it will accept from 128 MB to 16 MB, which is
  still above anything this application asks a catalogue for. It also gained certificate
  verification for `ssl:` targets as an opt in; this release does not turn it on, and no
  catalogue Endpaper reaches uses TLS.
- **The frontend suite runs on vitest 5**, from 4. Nothing a member sees changes. Two of its
  new defaults are worth knowing when writing a test here: mocks are cleared before every
  test, and an asynchronous assertion that is not awaited fails the test on its own, where 4
  printed a warning and settled it at the end of the test. The suite passed both without an
  edit: 189 files, 3,777 tests.

## v0.16.0

_2026-09-12_

- **A Kobo import no longer says you own a book you borrowed.** A Kobo records how each book
  arrived, and Endpaper was reading that and throwing it away. An OverDrive library loan and a
  Kobo Plus subscription title now arrive with ownership unknown; a book you bought or put on
  the device yourself still arrives as owned. **A Kindle Unlimited title still arrives as
  owned**, because the one element that separates a subscription borrow from a purchase is in
  neither published example the reader was built from, and an arm that cannot be shown to fire
  is not worth writing.
- **The book page shows what a store calls a book, beside the ISBN**: an Amazon reference off a
  Kindle catalogue, a Google Books reference off a Play Books export. **Text rather than a
  link**, because an Amazon reference names an edition on the marketplace that issued it, which
  is not recorded and cannot be guessed, and sending you to a storefront from inside your own
  catalogue is a thing to ask for rather than to assume.
- **A wrong identifier can be removed.** Each reference on the book page carries a control that
  deletes it, and any member who can edit the book can use it: the row carries no member of its
  own, so its permission is the book's. Removing one is not quite undoable, and the app says so
  where you do it: re-importing the file usually writes it back, but not when the book already
  holds the ISBN that file carries, which is the ordinary case for a Play Books export.
- **A Kobo bought before 2012 cannot tell a sideloaded book from a purchased one**, and neither
  can anything else: calibre does not distinguish them on that firmware either. Nothing on your
  shelf changes, because both count as owned. Named at the point it matters rather than guessed
  at.
- **A book file you import now records what Amazon and Google call it.** An EPUB that labels
  its own identifier `ASIN`, `AMAZON`, `MOBI-ASIN` or `GOOGLE` has that kept beside the ISBN,
  the same references a Kindle or Play Books import already writes. **The value decides, not
  the label**: `MOBI-ASIN` is where Kindle files keep an Amazon code, and it is also where
  Calibre writes a filler when there is no code, so a value that is not an Amazon code is
  dropped. Measured over 931 books from one household's library, 16 of its 31 such records
  are a real code and 15 are filler. **Every other label is refused**, each for its own
  reason: a uuid and Calibre's own internal id are numbers nothing here reads, an ISBN
  belongs in the ISBN field, and two of the fifteen labels that library carries are not
  scheme names at all.
- **An Adobe Digital Editions import reads the catalogue's own identifier as an ISBN where
  the value is one.** That catalogue publishes no scheme, so the check digit decides rather
  than a label, and an identifier that is not an ISBN is left alone. **Every identifier on a
  record is tested and not only the first**: of the 4 ISBNs found across 79 real EPUBs, all 4
  were reached only by looking past the first entry.
- **An ISBN labelled `ISBN:` or `isbn_` is now read the same as one labelled `urn:isbn:`.**
  Four readers each decided for themselves how a file spells that label and two of them
  refused the spellings the other two accepted, so the same book imported from two places
  could keep its ISBN once and lose it once.
- **Books imported from Google Play Books are looked up by their Google Books volume id**, on
  the book and across the library, instead of by title and author. Enriching one book asks
  one service instead of eight, so a 900 book import makes 900 requests rather than 7,200 and
  spends about three minutes waiting rather than fifteen. **The match is the volume Google
  filed the book under** rather than the best guess from a title, which is what decides
  whether you get the right edition. Where the id is stale or unknown the title search still
  runs, so a wrong id costs a book nothing.
- **A catalogue answering with a malformed body is an outage rather than an error page.** A
  reply nested deeply enough to overflow the parser used to escape as a server error on the
  Open Library, lobid and VIAF paths; it now degrades the way every other unreadable answer
  already did.
- **The rule requiring a database constraint on every enumerated column now reads the
  database.** It read the model file, so a constraint declared in the model and installed by
  no migration satisfied it completely, while the deployment carried nothing. Both drift
  directions are now covered. Nothing was missing when it was checked: 29 constraints
  declared, 29 installed, the same set both sides.
- **The guard that strips comments before reading the source was editing the source.** It cut
  at any `//` and any `/*`, including inside a string literal, so every rule built on it saw
  less than it claimed. Measured over the 456 modules in the app, it deleted 4,577 characters
  in 12 of them, 3,223 of those not whitespace: a third was truncated URLs and the rest was
  ordinary code, including sixteen lines of markup swallowed by an `image/*` in an attribute
  and a request header swallowed by a comment quoting a media type. Three of the ten modules
  affected are the file readers behind the rule that keeps a book file off the network.
- **The palette contrast figures quoted in the interface's own source are computed rather
  than written down**, over every palette that exists rather than the seven that existed when
  they were first measured. The one pairing that draws as a tint over a card had never been
  measured as it actually draws; it is now, and it sits below the readable floor on seven of
  the ten palettes.
- **A catalogue target's index names can no longer hide a search clause behind a NUL byte**,
  which the database stops reading at. **An OPDS server's address is bounded at 255
  characters and in bytes as well as required to be `http` or `https`**, so a restored
  archive cannot park an unbounded payload after the scheme. A character limit alone bounded
  no bytes at all: a value carrying one malformed byte and a megabyte after it read as nine
  characters and stored 1,000,009.
- **A Calibre import keeps the Amazon and Google Books identifiers the library's own table
  carries**, in every marketplace spelling Calibre writes. Types no reader here can produce a
  value for, `goodreads` and `mobi-asin` among them, are declined rather than guessed at, and
  the reason each was declined is written down.

## v0.15.0

_2026-09-11_

- **Two more libraries import: Adobe Digital Editions, and Moon+ Reader on Android.** Six stores
  now, from Settings, Your library. Adobe's catalogue is XML rather than a database, and Moon+ is
  read out of the backup the app itself writes.
- **A book from a store that cannot say whether you own it now arrives unconfirmed rather than
  owned.** Adobe Digital Editions is a fulfilment client for public library loans as much as for
  books you bought, and its catalogue records both identically: the loan lives in the protection
  on the book file, which Endpaper does not open. So those books arrive with ownership unknown,
  and you can set it yourself. **Every store import before this wrote "owned"** whether or not
  its store had established one.
- **What a store knows a book by is now kept.** A Kindle library carries an Amazon reference on
  every entry and a Google Play Books export carries a volume id, and both were read and thrown
  away, because a book had one identifier field and it was the ISBN. They are stored beside it
  now rather than in it: an ISBN lookup check digits what it is given, so an Amazon reference put
  there would have matched nothing and spoiled duplicate detection for the books that do carry
  one. Nothing searches on them yet.
- **A Kobo import still calls an OverDrive loan and a Kobo Plus title owned**, and a Kindle
  import still keeps a Kindle Unlimited title. Both readers said so already; this is the release
  where the distinction became visible, and narrowing it is tracked.
- PocketBook's Android app and FBReader were looked at and not built, and the reasons are
  written down: no published reading of PocketBook's database exists, and FBReader's is published
  only for a version closed since 2017.

## v0.14.1

_2026-09-11_

- **A device or a store library can now be imported, from Settings, Your library.** Pick a
  Kobo's database, a Google Play Books Takeout archive, an Apple Books library off your Mac or
  Kindle for PC's catalogue. The file is read in this browser and nothing is uploaded. Several
  can be picked at once, and a source that cannot be read is named with the reason and costs
  that source alone while the others arrive.
  **The Kobo and Play Books readers shipped in v0.14.0 and no member could reach either**: they
  were libraries with no screen in front of them, and that release described both as things you
  could do. This is the release where that became true.
- **A tolino is expected to work through the Kobo reader**, and the card says so along with what
  that rests on: a tolino runs Kobo's software and keeps the same file, this reader was built
  from calibre's Kobo driver, which handles both, and **it has never been run against a tolino**.
  Two things are worth reporting if you have one: books missing after an import, the sideloaded
  ones especially, and a book borrowed from the tolino shop that arrives as though it is owned.
- **An Apple Books library on your Mac reads as a library.** It costs its reader and no engine,
  over the same one the Calibre import already loads. What an Apple Books library cannot say is
  stated rather than guessed at: no publisher, no series it can name, and a format taken from
  the book's own file rather than from a code nobody documents. Copy the `-wal` file across
  beside the database if there is one: Apple Books writes recent changes there, and a database
  copied without it can read as though the library is empty.
- **A Kindle for PC library reads off the machine, metadata only.** The desktop app keeps a
  catalogue of the account's library beside the downloaded files, and Endpaper reads it in the
  browser: the title, every author, the publisher and the publication year. A sample is not a
  book somebody owns and is not imported, nor is one issue of a magazine or a newspaper, and
  the count of what was left out is reported beside what came in. Nothing here opens a book
  file or goes near the protection on one. **Kindle for Mac is not covered**: the current app
  keeps no such catalogue. The catalogue carries Amazon's own reference for each book and
  Endpaper has nowhere to keep one yet, so an import brings the four fields above and no
  identifier.

## v0.14.0

_2026-09-10_

### Security

- **A household OPDS server's address is resolved and pinned before the request is made.** The
  name is looked up once, every address it answers with is classified, and the connection goes
  to the literal address that passed, carrying the name as the `Host` header and as the TLS
  server name, so no second lookup can move it. **Link local is refused**, which is the range
  that is never a household's own server and is where a cloud metadata endpoint sits. Loopback
  and private space stay admitted, because that is where a household's own server is: this
  closes one range rather than the class.
- **A text ceiling binds on bytes as well as characters**, so a value carrying a NUL cannot
  walk past one on the restore path.

- **A note the library cannot see now says so on screen**, and the box you write one in says
  what the default is before you write it: a note added in the app is visible to every member
  who can see that book. A badge cannot un-publish a note somebody typed believing it was
  private, which is why the sentence sits at the writing end as well as the reading end.
- **A catalogue is asked only where it collects**, where a remit is known. Every catalogue row
  now carries the registration groups it serves, and a source with a remit is not asked outside
  it. Two rows have one today and both were measured to cost nothing: the Greek national
  library answers nothing at all outside its two groups, and every answer the Austrian one
  gives outside German language publishing is already given by a source asked earlier. Where
  the sample shows a catalogue holding books nobody else holds outside its group, it keeps no
  remit and is still asked everywhere.

- **A review carried by an imported CSV lands as a private note**, readable by the member who
  imported it and by nobody else, an admin included. It was landing in a note every member of
  the instance could read, under the importing member's own name, and a column an old app
  called "private notes" was one of the headers that got there. Notes written through the app
  are unchanged: they stay visible to whoever can see the book. **Reviews imported before this
  version stay shared**, because nothing records that a note came from an import, and they can
  be deleted like any other note.
- **A restore writes a cover only when the bytes are an image this app serves.** It was
  deciding from the archive entry's filename and never from its content, so an archive could
  put anything at all into the covers directory under a cover's name. An entry that fails the
  same test an upload gets is skipped, named in the log and left out of the restored count,
  rather than failing the restore: the covers are written after the database is committed.

- A stored catalogue or OPDS login is now sealed against the address it may be sent to as well
  as against its source, so an envelope cannot be opened beside an address a hand edited archive
  or a stray `UPDATE` put next to it. **Upgrading costs you no catalogue login**: one stored
  under the previous scheme is opened and re-sealed the first time it is used, at the address
  this build publishes for that catalogue and nowhere else, so nothing has to be entered again
  and no key or recovery phrase is involved. A login for your own OPDS server stored under that
  scheme is refused rather than carried over, because its address is one somebody can edit; no
  released version could store one.

### Added

- **The no-custody promise is a test rather than a reading.** `backend/tests/test_no_custody.py`
  asserts, as an equality in both directions, which routes accept an uploaded file: a backup
  archive, a cover, the login background and four catalogue imports, and no book. It also
  asserts that no mapped column carries bytes. A route joining or leaving that set is now a
  decision rather than an edit.

- **The importer has a reader per service where a service needs one.** Two export shapes cannot
  be a candidate header name: a cell packing a publisher, a year and a format into one value,
  and a library export that is nested JSON. `backend/import_readers.py` is the contract, a
  reader is handed the decoded text and nothing about how the file arrived, and a service that
  fits the candidate names is still names alone and no code. Which reader read a file is chosen
  from its header row, reported on the preview, and can be named by hand.
- **The import preview says how it read your file, every time.** Which reader ran, including
  the ordinary one, and how many rows the file marks as deleted, including none, with the column
  that marks them. A screen that says nothing when the answer is the ordinary one cannot be
  checked, and a wrong reading then looks exactly like the common case.
- **LibraryThing's `Publication` becomes a publisher, a year and a format.** One cell,
  `Gallimard (1979), Poche`, that was previously read as nothing at all. The bracketed year is
  the anchor, so a publisher whose own name holds a comma survives, and a cell with no bracketed
  year is a publisher and never an invented year.
- **Openreads' `readings` becomes a finish date.** The finishes are the odd numbered parts of
  the cell, so a start is never read as a finish and a book part way through gains no finish
  date.
- **The Biblioteca Nacional Argentina joins the catalogue chain**, asked about an ISBN and
  never about a title. It is the first source that is free and needs a login, and the first
  whose login ships: the library publishes a username and password on its own page for
  librarians, and Endpaper carries that pair, so the source answers on a stock install.
  A library with its own account at that library enters it under Settings and that is what
  gets used instead, and a deployment can pin `CATALOGUE_CREDENTIAL_BNA` over both. The
  settings screen names which of the three is in force. Measured against the 500 ISBN sample
  this repository already holds: of the fifty Argentine ISBNs, it answers ten, four of which
  no other free source in the chain holds.
- **A catalogue's own published login can ship with the build**, below anything a library or
  a deployment supplies. One source has one today. Removing a login entered under Settings
  falls back to the shipped one rather than to nothing, and a login that is in force and
  cannot be read never falls back at all, so a rotated key stops a source answering instead
  of quietly authenticating as somebody else.
- **A password reset that does not need a mail server.** A member who cannot sign in asks
  from the login screen; an admin approves it under Settings, Data and accounts and is shown
  a one time code once, which they pass to the member out of band. The member spends it on a
  new password. An admin can only approve a request a member made, never start one, and
  redeeming ends every session on the account and leaves a permanent record on it of who
  approved the reset, which the member reads on their account screen. Refused under `ldap`
  and `proxy` with a message naming the system that holds the password.
- **A command line reset for a library with exactly one admin**, who has nobody to approve
  their own request: `docker compose exec endpaper python -m recover <username>`. See
  `README.md`.
- **Confirming a new account's address**, off by default and turned on by *Accounts are open
  to people outside the household* under Settings, Data and accounts. With it on, a new
  local account must return a code sent to its address before it may sign in, and an admin
  can confirm an account instead, which is the path for a deployment with no mail server.
  The account records who confirmed it. Accounts that already exist are unaffected.
- **Add a book by pointing at its EPUB.** The scan page takes files beside the camera, the ISBN
  box and the title search, reads the title, authors, series, publisher, year and language out
  of them, and fills the same review queue rapid scanning fills, so a pick is reviewed and
  committed the way a shelf of barcodes is. **The file is read in your own browser and the
  application never takes custody of it**: only what the file said is sent. A file that will not
  open stays in the queue with its name and the reason rather than failing the batch. Both EPUB
  2 and EPUB 3 spellings are read, which is not a detail: measured over 79 real files, the ISBN
  arrives as the identifier's own text in all four files that carry one, through neither
  documented scheme.
- **Read a household's own OPDS server.** Calibre-Web, Komga, Kavita, Ubooquity and anything
  else serving an OPDS 1.x Atom catalogue. An admin adds the server's feed address and, where it
  needs one, a login sealed with the same key every other stored credential uses; any member can
  then sync it, and what the feed lists arrives in the catalogue as books they own. Titles and
  authors only: measured across seven self hosted servers, none emits an identifier, so what a
  book **is** still comes from the catalogue chain. Matching is by ISBN where the feed carries
  one and by title otherwise, and a sync fills gaps and never overwrites what somebody wrote.
  Only an entry saying the member holds the book is taken: a title a server offers to sell or
  lend is passed over, because an entitlement is not a holding.
- **Import a Calibre library from its own index.** Settings, Your library: choose a copy of
  `metadata.db` and every book in it is read in your own browser, with the ISBN, the series and
  the position in it, the publisher, the language, the description and whether the book has a
  file. The `metadata.opf` beside each book is an optional second pick that fills in what the
  index left empty. Nothing is written until the counts have been shown. **Copy the file first
  and import the copy**: a Calibre library has exactly one writer and the card says so where
  you are standing.
- **A file whose own metadata says nothing is offered a catalogue lookup.** The scan page's file
  pick takes a whole folder, reads what the name and the folders above it carry, and offers what
  the catalogues answer. The lookup is offered rather than automatic and paced, so a folder of
  three hundred does not spend a morning's search budget in a minute. Files in formats Endpaper
  does not read are counted and reported rather than ignored.
- **Read a `.mobi`, `.azw` or `.azw3` picked on the scan page.** The three are one Palm
  Database container and one reader: the metadata is in the EXTH block inside record 0 and
  needs no decompression, so it costs no dependency and no WebAssembly. Title, authors,
  publisher, ISBN, publication year, language and description, all in your own browser.
  **The ISBN arrives as its own typed record** rather than as a string to be sniffed, which
  is worth more here than the same fact anywhere else in this set. A Palm Database that is
  not a MOBI, from eReader, Plucker or PalmDOC, and a KFX container, are each refused as one
  entry rather than breaking the import.
- **A folder of chapter files is one audiobook, not thirty books.** The picker reads M4B and
  tagged MP3 in your browser and groups the files that are one work before anything is
  queued: files naming an album belong to that album on the folder they share, files naming
  none belong to their own folder, and an M4B naming none is a book on its own. The queue
  says how many files each candidate was made of, lists them, and offers to file them
  separately. Nothing is written until you press Add all.
- **`.mp3` joins the file picker**, which it could not do before the grouping rule existed:
  admitting it earlier would have filed two hundred tracks as two hundred books.
- **FictionBook files are read on the scan page**, `.fb2` and `.fb2.zip` both. FB2 separates
  what every other format in the set runs together: each author arrives as first, middle and
  last name rather than as one line, and a series arrives with its position beside it. Title,
  ISBN, publisher, year, language and the annotation come too. It is the first format Endpaper
  reads that carries a series as a typed field. Nothing is uploaded: a `.fb2` is read a header
  at a time off the front of the file, and a `.fb2.zip` through the same archive reader the
  EPUB path uses.
- **A comic is a book with a format of its own, and Endpaper reads a CBZ.** `Comic` joins
  Hardcover, Paperback, Ebook and Audiobook, so a comic can be filed, filtered and imported as
  what it is rather than as `Other`. A `.cbz` picked on the add-from-a-file panel is read in
  your own browser: where it carries a `ComicInfo.xml` it yields the series, the issue number,
  the writer, the publisher, the year, the language and the summary, and where it does not,
  which is the ordinary comic, the file name and the folder above it take over. An importer's
  `Comic`, `Graphic novel`, `Manga`, `CBZ` or `CBR` column lands on the same format.
- **CBR is not read, and that is a licence rather than a gap.** A CBR is a RAR archive and the
  standard decoder's licence forbids using it to recreate RAR compression, which is not
  something a published image can carry. A CBR named in an export, or attached to a book in an
  imported Calibre library, still files as a comic.
- **A PDF picked in the importer is read for what it says about the book, and handed to the
  filename lookup when it says nothing**, which is the common case rather than the broken one.
  Measured by the reader that ships over 123 PDFs from four folders of one household's book
  share: **66 of them, 53.7%, carry a title worth using, and 3, 2.4%, carry an identifier of any
  kind**, two of those three being a DOI rather than an ISBN. Where the file names a title, an author, a publisher, a language,
  a year or a description, the draft is filled from it; where it names nothing usable, the file
  goes to the catalogue under its own name, which is the path that was already there. A PDF
  that is encrypted, damaged or not a PDF at all is one failed entry with a reason, never a
  stopped import. **Nothing was added to the bundle**: the reader is the app's own and ships as
  5,520 bytes gzipped, loaded only when a `.pdf` is picked, against pdf-lib 1.17.1 at 179,941
  and pdfjs-dist 6.3.289 at 502,948, the cheaper of which would have read fewer fields than
  this does.

### Changed

- **The guard behind "a member's book file cannot leave the browser" now says what it covers
  and what it does not.** It matches six names and one import shape, under a docstring that
  claimed anything by which a module could put bytes on the wire. The alternation is unchanged,
  deliberately: an arm per spelling would make the overclaim worse by looking thorough. The
  README and the feature list now say what actually holds the promise up, which is that no
  route accepts a book file.

- **A zipped FictionBook is read the way a bare one is.** The reader takes the header off the
  front of the entry and stops there, rather than inflating the whole book to reach the two
  kilobytes at the start of it. Both doors read the same 256 KiB and answer the same way about
  what they found, and a read that stopped early because that was all it needed is told apart
  from a file that would not open.
- **The window that says a year read out of a file is plausible has one home.** `[1450, 2100]`
  was declared three times, in `lib/fileName.ts`, `lib/mobi.ts` and `lib/pdf.ts`, each with its
  own copy of the comparison. It is `lib/bookBounds.plausibleYear` now. No behaviour changes.

- **The API describes itself as a catalogue of books rather than of physical books**, which
  it stopped being when the file readers shipped. The description is the one the OpenAPI
  document publishes and the generated client carries, so it is what anybody writing against
  this API reads first. `docs/featurelist.md` gains the whole family it never mentioned:
  drafting from files, importing another app's export, importing a Calibre library, and
  reading a household's own OPDS server. It also stopped saying MARC is deliberately not
  built while documenting MARC21 import and export elsewhere in the same file, and stopped
  calling a Z39.50 client deliberately not built when the image carries the library and
  `docs/architecture.md` calls the client provisional rather than refused.

- **A catalogue refusing to answer no longer reads as a book nobody holds.** These endpoints
  report every error as HTTP 200 carrying a diagnostic, and a lookup read that as an empty
  answer, so a credential that stopped working, an unsupported record schema or a database
  name that does not exist all told a member their book was not in the catalogue. A lookup
  that reads no record from a response carrying a diagnostic now reports the source as
  unavailable, and where nothing else answered either that is what the whole lookup reports:
  "try again" rather than "type it in by hand". A diagnostic **beside** records changes
  nothing, because some catalogues send both.
- **A record from the Argentine catalogue is attributed to it** rather than to the Czech
  national library, whose reader it shares.
- **A subtitle no longer keeps the slash the catalogue prints after it.** Both catalogues in
  the bare Dublin Core dialect write `title : subtitle /`, and only the title was cleaned.
- A provider that cannot answer for want of a credential says "Needs an API key or a
  catalogue login" rather than naming the key alone, because those are now two different
  things kept in two different places.
- **What is private stays on the instance it was added to, and that is now a property of
  the payload rather than of every client.** A private book is never sent, not merely never
  shown: a rule the client carries is one copy per client, including clients written
  against this API by people this project cannot correct. The set of serialisers that may
  build a payload for a reader with no account is pinned by name with a reason each, so a
  second one is a decision rather than a signature nobody reads. Nothing a member sees
  changes.
- **Lending to a borrower whose name the database reads as empty answers 422 rather than
  500.** A name beginning with a NUL character is a name to look at and no name to SQLite,
  which counts characters up to the first one, so the row was refused by the database after
  the request had been accepted. It is refused at the door now, naming the field. Measured:
  166 of 1,642 route outcomes change, every one from 500 to 422, and nothing that used to be
  stored is refused.
- **A loan is issued by the instance holding the book.** `loaned_by_user_id` is only ever
  the member this instance resolved from a session, and no request model may carry it. That
  was true and is now enforced, because a sync handler, an importer or a client outbox
  binds that field from its input by default and nothing about the shape of such a feature
  looks wrong at review.
- `POST /auth/register` answers `RegistrationOut` rather than `Token`. The token is nested
  and is absent where the account has an address to confirm first, because an account that
  may do nothing does not get a session.
- A catalogue login loop on the book lookup and search paths resolved the credential
  encryption key once per source. It resolves it once for the request now, so a deployment
  holding several sealed logins pays one keychain read per lookup rather than one per
  source, and a deployment whose key is gone pays one rather than one per source to learn
  that nothing is readable. A roster with no credential door still resolves no key at all.
- `docs/security.md` now says a hosted deployment serving more than one tenant may offer
  stored catalogue credentials, and what that costs: the operator holds the key and can
  decrypt every one of them. It also says the only way to withhold the feature, and warns
  that a read only key file is not it. The recipe has tests, where published operator
  guidance of this kind had none.
- **The content security policy grants `script-src 'wasm-unsafe-eval'`**, which is what lets a
  browser compile the SQLite engine the Calibre import reads with. `'unsafe-eval'` and
  `'unsafe-inline'` are still refused for scripts, and the whole policy is now pinned by exact
  equality in a test.
- **Endpaper is now under the MIT licence**, where it was Apache-2.0. The condition is the
  whole of it: keep the copyright notice and the permission text with any copy. The copyright
  permissions do not narrow, and one thing you had in writing is gone: Apache-2.0
  granted a patent licence from every contributor expressly, and MIT says nothing about
  patents at all. The NOTICE machinery goes with it, which is an obligation dropped rather
  than a permission lost. The About card's badge, the `LICENSE` file, both package manifests
  and the badges the README and the Docker Hub page draw all say MIT, and a test now fails
  when one of the four files that declare it disagrees with the others.
- The no-custody predicate that keeps a member's book out of a request body refuses families
  of binary type rather than four names: it admitted six spellings of a buffer, `DataView`
  among them. The rule that forbids a module mock is parsed rather than matched by line shape,
  and a contrast band that had been quoted in prose is recomputed from the palettes that exist.
- Every backend test module that walks the source tree asks one rule what vendored code is, and
  a guard catches the next one that decides for itself. `docs/data-model.md` has a section for
  every table now, including the two that hold credentials.
- The refusal a reader gives when the browser cannot inflate is reached by a test in all three
  places it can fire, rather than being refused in two and asserted in neither.
- Two file readers cited a rule at an address that had moved, crediting `readEpub` for a
  promise it stopped stating when the promise moved to the reader contract. Both now cite the
  contract, and the guard keeping a member's book out of a request body reads every module
  rather than the one it was written against.
- **A book catalogued from a file picked out of a folder records where that file is**, so it can
  be found again. Endpaper still never receives the file: what is sent is the folder you picked,
  the path beneath it, and the size and modification time the browser already had. A file picked
  one at a time records nothing, because there is no folder to name, and the picker says so.
- **A file reported missing can be found without opening its book.** Every flagged reference on
  the shelf you can see, newest miss first, paginated. There is no per member view: a reference
  carries no member of its own, so its visibility is its book's.
- **A Google Play Books library imports from a Google Takeout archive**, read in the browser like
  every other file route. The archive's books are named `.pdf` and are EPUBs, so the format is
  decided from the bytes rather than the name, and each goes to the EPUB reader that already
  exists. A file the sniff refuses is one named book rather than a broken import. The Google
  Books volume id in each sidecar is the only identifier such an archive carries: there is no
  ISBN anywhere in one.
- **The scan queue's per row controls name the book they answer**, so a queue of thirty files is
  navigable by button list.
- **A book can carry references to the files it was catalogued from.** A reference is a root
  you confirmed, the path beneath it, and a fingerprint; **Endpaper never receives the file**,
  so nothing stored has been read or checked by the server. It is reported by a client and
  re-checked by one: a sighting refreshes the fingerprint, and a miss flags the row rather than
  deleting it. The scan page does not send one yet.
- **A device you own can be read as a library.** Kobo first, over the same SQLite engine the
  Calibre import already loads, so a second store costs its reader and no engine. A store that
  cannot be read is one skipped source and never a broken import.
- **A queue of offered catalogue records can be kept in bulk, and those names can be asked
  about again.** A folder of three hundred files that matches most of them was one press per
  row. Keeping every name at once discards nothing: a row kept that way says so, is counted
  back to you, and has a press of its own that offers the catalogues those names again. A row
  you keep one at a time is still final, and now says so. The second pass may spend the search
  budget again, which the queue tells you before you press.
- The record every file reader answers with, the identifier type they build and the entity
  refusal they apply moved from `lib/opf.ts` to `lib/fileReaders.ts`. Six modules that parse no
  package document no longer import the EPUB half of the app to say what a book is. The record
  keeps its name, because the field that reports an EPUB package version is still in it.
- Three test modules stopped keeping their own copy of the walk over the backend source tree,
  so what counts as vendored code is decided in one place. Each walk is now driven against a
  constructed tree with each kind of vendored path put in front of it, rather than observed
  against this one.
- The three readers that open a zipped file take what a zip's refusal means from one
  declaration and supply only their own "this is not that kind of file" sentence. Three copies
  of the same mapping differed in one line each, so a fourth zipped format copying the block and
  getting a shared arm wrong would have compiled and shipped with nothing red.

### Fixed

- **A PDF's inflated output and its object stream parses are charged to the same budget as the
  bytes read off the file**, so a crafted file cannot spend the three separately. Measured with
  inflation uncharged: a 1,562,153 byte file drove 1,593,843,488 bytes through the decompressor
  for 6,135,579 bytes of the 33,554,432 byte budget and was read as `ok`; it now stops at
  33,431,328 bytes inflated and is reported damaged. An object stream's members were parsed
  uncharged and nothing requires two of them to name different offsets: 8192 members at one
  offset holding a 64 kB string took 7,742 ms and 741 MB for an 18,942 byte file and answered
  `ok`. No file in the reference corpus is known to spend more than a few MB of the budget.

- The three file readers that took a publication year with no plausibility window now apply
  one. An EPUB's `dc:date`, a CBZ's `ComicInfo.xml` `<Year>` and a FictionBook's
  `publish-info/year` or `title-info/date` all go through `lib/bookBounds.plausibleYear`, so
  Calibre's undefined date of `0101-01-01` no longer drafts a scanned book as published in the
  year 101. Seven readers now share the one window; four of them had none.

- **A count of table columns is no longer written down anywhere.** It sat in six published
  places and was recomputed in none, and the README had already drifted a column behind the
  table. Every sentence works without it, so the number is gone rather than guarded, and a
  rule building its pattern from the column definitions at run time refuses it coming back.
- **Two stale table counts in the data model documents are gone the same way.** One said
  thirteen tables and one said sixteen, against twenty, counted by grep and by an `ast` walk
  of the models.

- **A Calibre library's index no longer reports a publication year no book could have been
  published in.** `metadata.db`'s `pubdate` was refused only for Calibre's own undefined date
  and was otherwise read as written, so a row carrying `1200-01-01` drafted a book as published
  in 1200. It goes through the same window as every other year read out of a file, which covers
  the undefined date as one of its own values. Measured over an 897 book library: 29 rows carry
  the undefined date and no row carries any other year outside the window, so this closes a door
  rather than changing what that library imports.

- **A PDF read on a runtime without a `utf-16be` decoder now loses one string rather than the
  whole format.** Both UTF-16 decoders are built where they are used instead of when the module
  loads: a label the runtime has no table for threw as the module was evaluated, which made the
  reader's import reject and showed every PDF in the pick as unreadable. The string falls back
  to PDFDocEncoding, and no other reader built a decoder that way.

- **A Calibre library no longer imports Calibre's own blanks as facts.** `metadata.opf` is
  written by Calibre from the same rows as the index, so the values it writes where nobody typed
  one, the year 101 and the author `Unknown`, were arriving back through the gap filling step
  after the index reader had refused them. Measured over an 897 book library, the 243 books with
  a file beside them: 57 books took the year 101 and 31 took `Unknown` as an author. They are
  refused at both doors now, and the disagreement count shown before the write falls from 99 to
  70 and the fill count from 120 to 61, because what it was counting was mostly not a
  disagreement.
- **A FictionBook whose `<date>` carries its ISBN beside the year is filed under the year**, and
  not under four digits taken out of the identifier. `ISBN 5-17-002238-0, 2001` read as the year
  22, which is small enough to pass every bound after it and so arrived looking like data. A run
  of more than four digits, `20140825`, now yields no year rather than 2014.
- **A bare `.fb2` of exactly 256 KiB that is not a FictionBook is reported as not one**, rather
  than as too long to read. Nothing had been cut off.

- **A title your old app says you deleted is not imported back.** An export can carry a column
  marking what the member deleted at the source, and nothing read it, so such a book came back,
  and came back visible to everyone on the instance: nothing on the import path sets the private
  flag and a book defaults to visible. Such a row is now dropped and counted, on the preview and
  on the result, so the numbers still add up to the lines in the file. The column is honoured
  wherever it appears, whichever service wrote the file and whichever reader reads it, so it
  rests on nothing being recognised. A file naming that column twice is refused rather than
  guessed at, because two columns of one name collapse into one value when the table is read.
- **One cell of an upload can no longer buy unbounded work.** An unpacker walks the parts of a
  compound cell, and the parts are bounded by the upload rather than by anything about a
  publication or a reading session, so a 5 MB file to a route that writes nothing and is
  reachable three times a minute cost 21.5 seconds of CPU. A date is now checked for shape
  before `strptime` sees it, and the scan for a format after a publication's year is bounded.
  Measured on one file with each bound switched off and on in the same process: 21.472 s against
  0.776, and 4.174 against 0.710.
- **A refusal no longer quotes a file back to its sender.** A file with no delimiter at all is
  one enormous header, and a 100,000 character line produced a 100,108 character 400. Every
  refusal in that path now bounds both how many headers it names and how long each may be.
- **A file broken on its first line is refused rather than answered with a 500.** Reading the
  header row is what parses it, and that read sat outside the handler that turns a malformed
  file into a refusal, so a file with bare carriage returns, or an oversized quoted header,
  reached a member as a server error.
- **A file of many columns no longer costs the import route minutes of CPU.** Deciding whether
  an exclusion column is repeated scanned the whole header row once per column, and nothing
  bounds a file's column count but the upload size: 80,000 such columns, inside the upload
  limit, cost 155.42 s of CPU against 0.112 s tallied once. On a route that writes nothing and
  allows three requests a minute.
- The credential encryption key no longer prints when a `KeyState` is rendered. The bytes
  are the recovery phrase, so one rendering disclosed the key that opens every stored
  credential.
- **A cut title no longer loses the whole book.** Any value too wide for its column was cut in
  UTF-16 units where the column and the schema count code points, so a cut landing inside an
  emoji produced half a character, the request was refused outright, and the book was lost
  rather than one field. It also refused at 250 emoji what the server would have taken 500 of.
- **A barcode whose lookup was still in flight when Add all was pressed no longer vanishes.**
  It had no draft, so it was not in the batch, and the queue was then replaced by the failures
  alone: the book was gone between the shelf and the catalogue with nothing on screen saying so.
  Everything the batch was never offered now stays in the queue.
- **A hostile ebook can no longer freeze the tab.** Two paths in the EPUB metadata reader
  grew with the square of a count the file itself chooses: deduplicating authors, and reading
  a parent's child elements. A file naming many authors took nearly a minute of frozen page
  where it now takes milliseconds, and both paths sat inside every size bound the reader
  declares.
- **What an audiobook's tags are not read for.** The album artist holds the narrator in real
  files and the date holds the year of the recording rather than of the book, so neither
  reaches a row rather than filing a wrong fact.

## v0.13.0

_2026-09-06_

### Added

- A shared conformance fixture set in `conformance/`, run by both test suites.
  Rules that must give the same answer in Python and in TypeScript are written
  down once, as JSON, with a JSON Schema that makes a drifted case file fail
  rather than silently run fewer cases. ISBN parsing is the first domain.
- **A login for a catalogue that will not answer without one**, stored encrypted. Several
  national libraries answer only to an account; the login goes in Settings beside the source
  it is for, is sealed before it reaches the database, and is sent to that catalogue and
  nowhere else. An operator may pin one through `CATALOGUE_CREDENTIAL_<SOURCE>` instead.
- **A 24 word recovery phrase for the key that seals them.** The app makes one for itself
  the first time it is asked and shows it once; it is kept in the machine's keychain where
  there is one, otherwise in a file only the app can read, and never in the database. It can
  be typed back in on another machine, and a mistyped or misread word is refused rather than
  becoming a different key. `CREDENTIAL_ENCRYPTION_KEY` and `CREDENTIAL_ENCRYPTION_KEY_FILE`
  supply one instead.
- A backup archive therefore carries catalogue logins that nobody can read without the key,
  which the archive deliberately does not contain. **Restoring onto a different machine needs
  the recovery phrase**, and Settings says so beside the field.
- **The rule that decides two spellings are one person has a name, and several groups can be
  folded at once.** The merge suggestions panel now says which name each group would be folded
  into, and one button folds every group ticked: all of them or none, in one request, with
  nothing written to any book. A group is held back where folding it would repoint a merge
  somebody already made, because a decision a person made outranks a rule's guess. The
  strategy is `matcher` on `GET /api/books/authors/suggestions`: `default` is every rule and
  `exact` keeps only the rules that group on an equal value, such as a shared ISNI. A matcher
  can only take rules away, so none of them proposes a grouping the default does not, and none
  of them folds anything: a stored ISNI is still the only thing that says two spellings are one
  person. Every name in a group keeps its own checkbox, and the batch folds only the names
  still ticked.
- **The classification filter shows a heading's words and still filters on its
  identifier.** A GND heading read as `4203576-4` in the filter panel and now reads as
  `Schatz`, while the filter itself still matches on the scheme and number together, which
  is what keeps one concept one filter rather than one per catalogue and per language.
- **The Spanish National Library joins the catalogue chain.** A book with a Spanish ISBN
  now resolves against the Biblioteca Nacional de España rather than only against whatever
  Open Library or Google Books happens to hold. Measured over the 500 ISBN sample committed
  to the tree: of the 15 Spanish ISBNs the free chain missed, the BNE holds 14. It is asked
  about an ISBN, never about a title, and it declares no registration group remit because it
  alone answers four books outside `978-84`, one Portuguese, one Argentine and two
  Uruguayan. The free chain now answers 395 of the 500 where it answered 377.
- Authors that share a confirmed ISNI are offered as one person on the merge suggestions
  panel, which is the first rule there that reaches a pen name or a transliteration. It is a
  suggestion like the other three: nothing is folded until somebody says so, and deleting
  the alias row puts the shelf back.
- **In library mode every member chases every loan.** The overdue page used to
  narrow to the loans a member lent or borrowed unless they were an admin, so a
  volunteer could see a book was out and not that it was late. With library mode
  on that arm lifts for everyone. Private books are as far out of reach as they
  were: the relaxation is about who is party to a loan, not about which books
  exist, and the shelf filter in front of it did not move.
- **A loan says how long the book has been away.** Every open loan on the loans
  page and the overdue page carries the number of whole days it has been out,
  and an overdue one carries how far past its date it is. Both are computed on
  the server, in the same place the overdue reminders read, so a row and a
  reminder cannot disagree about the same loan.
- **An SRU server, on the published catalogue's own two switches.** A published
  catalogue can be searched by a person; being searched by another institution's
  software needs a protocol, and the one this domain uses is SRU. `/sru` takes a CQL
  query and answers MARCXML, and `operation=explain` tells a client which indexes exist
  without anybody having to ask a human. It exposes exactly what the public catalogue
  exposes and not one row more: the same gate, the same rows, the same rate limit
  counter, and records from the same MARC writer the export uses. A hostile query is
  bounded five ways on the parse and once more on what it costs to run, and refused as
  an SRU diagnostic in a 200, which is what an SRU client can read, rather than as a
  status code it cannot. With library mode off the endpoint does not exist.
- A **filing rule** per classification scheme, which is how that scheme's call numbers
  sort. Dewey files a notation as its own text, Library of Congress files by class letters
  then class number so `BF75` stands before `BF575` as it does on a shelf, and a scheme
  with no rule of its own files as text and offers no shelf order. The library can be
  ordered by Library of Congress call number as well as by Dewey.

- **Search harder.** A catalogue can be slow enough that the shared 4.0s deadline cancels
  it before it answers, which makes switching it on a burned connection and never a
  record. Such a catalogue is now left out of the ordinary title search and reached by
  asking for it, under a longer deadline of its own. The search panel offers it after a
  search comes back, names the catalogues it would add, and says so instead of "no
  matches" when every catalogue this library has switched on is a slow one. Nothing
  changes on the ISBN path, which already reached a slow catalogue only after every
  faster one had missed.
- The catalogue settings section says on the row when a catalogue is left out for being
  slow, so off because it is slow does not read as off because it is broken.


### Changed

- `GET /api/settings` reports four new facts about each catalogue source: whether a login is
  held, a masked username, whether the deployment pinned it, and **whether one is stored that
  the current key cannot read**. The last is the state that would otherwise be silent.
- The provider list in Settings gains a tenth catalogue, enabled by default and reorderable
  like the rest.
- The shelf order reads a stored key instead of building one. A classification row now
  carries the key its scheme's filing rule returns for its number, written whenever the row
  is written and backfilled for existing rows. The order used to compile a twelve arm `CASE`
  per classification row on every listing: the worst case a member could construct cost
  2.3 s of database time per request on one box and 3.2 s on another.
- A catalogue record whose ISBN is wider than the column now loses that field rather than
  carrying it. A malformed identifier used to cost a whole search row, since the search row
  schema refused it; it now costs the identifier only.

- Library mode now opens on the dense list rather than on whatever view was
  last chosen, and remembers changes made to it separately. Turning library
  mode on no longer overwrites a household's view, and turning it off again
  returns it unmodified. Nothing already stored is reset: the household keeps
  the key it has always had, and library mode gets one of its own.

- A catalogue's address, transport, query indexes, record format and page sizes are data
  on one typed row per source, and its parser stays code: eleven near identical adapters,
  five ISBN lookups and six title searches, are one request builder and a reader chosen
  per row. Adding a national catalogue is a row, plus a reader only when its record format
  is genuinely new. Nothing a household sees changes: the same sources, asked in the same
  order, returning the same records. The database table those rows will live in is created
  and seeded here and deliberately not read yet, because reading an address off a row is
  the decision that lets somebody supply one, and that has its own ticket.
- The German interface no longer addresses the reader informally, and does not address
  them formally either. 82 strings were rephrased to carry no address at all, so one
  catalogue reads correctly in a household and in a library without either being told
  which it is. German has the machinery for it: the infinitive for an instruction,
  `eigen-` for a possessive that carries weight, a plain article for one that does not,
  the passive, and `wer …` for a conditional about the reader.
- The published catalogue was the one section written formally, addressing a visitor
  formally while the rest of the app was informal. It reads the same as everything else
  now.

- A national catalogue is asked only about the ISBNs it could hold. An ISBN names its own
  registration group, and a catalogue whose collecting remit is one group is skipped for a
  book from another: the National Library of Greece for `978-960` and `978-618`, the
  Austrian National Library for `978-3`. Measured over the committed 500 ISBN sample,
  1.396s per lookup becomes 1.279s and the second phase makes 518 requests instead of 753,
  for the same 377 books. The rule applies to the sources asked one at a time and never to
  the leading pair, which is gathered and so costs its slowest member rather than their
  sum. A catalogue may carry a remit only where there is no book it alone answers outside
  it, which is why the Czech National Library carries none.
- The provider list on the settings screen says which registration groups a catalogue
  collects, which is the third thing a row can be beside on and off.
- **A subject heading now carries the vocabulary the record declared and the
  identifier it gave.** A Greek record saying `Ευρώπη` also says that the heading
  comes from `nlgaf`, the National Library of Greece's own authority file, and
  that its number there is `urn:nbn:gr:nlg:01-A273635`. Both were discarded: the
  identifier reader accepted a German `(DE-588)` prefix and nothing else, which
  dropped **11 of 11** of that catalogue's identifiers and 27 of 718 across four
  catalogues measured on 2026-08-31. Nothing is mapped between vocabularies and
  nothing is guessed: a heading whose record declared no vocabulary stays
  unlabelled.
- **Nothing on screen changes.** No column holds either value yet and nothing
  reads them: the tag suggestion and the `categories` string both take the words
  alone, and showing one word twice because two vocabularies claim it would be a
  worse page. This is the half a later change needs in hand, and it is worth a
  line only because the identifier stopped being thrown away.

- **A house rule that compiles every Python file under `backend/` and fails on any compile
  time warning.** An invalid escape sequence in a non raw string is a `SyntaxWarning`
  today and a `SyntaxError` on CPython's schedule, at which point the file stops importing
  and every house rule in `test_house_rules.py` goes with it. Nothing here read that
  warning. The walk covers the tests and the migrations as well as the application
  modules, because the failure is at import and does not care which a file is. ruff's
  `W605` is selected in the same change as the fast path: it reports the same escape with
  a column and an autofix, before the suite runs.
- **The catalogue roster's size is recomputed wherever the tree spells it.**
  `backend/tests/test_roster_counts.py` takes a census of every number written beside a
  roster noun across the backend, the docs that ship, the root Markdown and the frontend,
  and requires a verdict for each: it names a cardinality computed from `sources.py` and
  is compared with it, or it records what the number counts instead. A candidate with no
  verdict fails and a verdict judging nothing fails, so neither half can rot, and no count
  is written in the guard. Adding one source had previously made twenty two prose
  statements stale, found in three passes each believing it was the last; six were still
  stale when this landed and five are fixed here. Four more in `docs/decisions.md` were
  corrected at the merge, and that register is read by the census since 2026-09-03.
- The wrapper that serialises `api:generate` refuses when a generation did not rewrite
  the schema. Two runs that
  die the same way produce two identical trees and a diff of nothing, and that clean diff
  had been read as verification.

**The first draft of this entry claimed "two identical strings from two vocabularies stop
being merged" as a user visible change and that was wrong.** `Record.subject_labels`
deduplicates by label before either consumer sees the subjects, and that property's own
docstring says both consumers would be wrong to show the distinction. The fold does keep
them apart inside the record; nothing downstream can tell.

**"The wire is byte identical" was also wrong, and was fixed in the code rather than in the
prose.** `categories` is a joined string of these labels and is stored on the Book, and the
first fold emitted surviving entries in key order, so a record carrying `Roman` undeclared
before `Informatik` declared answered `Informatik; Roman` where the rule it replaced
answered `Roman; Informatik`. The fold now groups by label, so a label keeps the place of
its first occurrence and the string is unchanged. `frontend/openapi.json` is separately
byte identical, which is about the schema and was never about this.
- `GET /api/books/search` answers with an object rather than a bare list: `matches`, plus
  `asked` and `unasked` naming the catalogues the fan out did and did not reach. It takes
  a `harder` parameter.
- The roster count census now reads `docs/decisions.md`. That register was excluded on the
  reasoning that a count in it is dated by the file's structure, which is true of
  `CHANGELOG.md` and false here: it carries no version headings and records decisions that
  still bind. Every one of the 15 candidates it holds now carries a verdict, 3 of them live
  claims the guard checks against `sources.py` and 12 of them records of what a figure
  counted when it was taken.

### Fixed

- **The unit the census counts a line in is now guarded.** It splits on the newline because
  that is what the publish gate counts, and `str.splitlines` also breaks on eight other
  characters, so a document carrying one would reach its thirtieth line earlier in the
  census than at the gate: it publishes, and the census has already stopped reading it.
  Nothing enforced that, and no file in the tree distinguishes the two units, so the guard
  takes a fixture and asserts it still discriminates before it asserts the answer.

- **The guard that recomputes a roster count in prose now reads every document the
  repository versions.** It walked seven globs, which reached 19 of the 42 Markdown
  documents in the tree and left four of the eighteen the published mirror carries with no
  verdict at all, including both test coverage registers. A document written in a directory
  nobody had listed was a document nothing checked. The walk is now what the repository
  versions minus what cannot hold prose about this application, so a document added
  tomorrow is judged by the commit that creates it.
- **A number in one table column no longer claims the roster noun in the next.** The claim
  grammar read across a cell boundary, so a row's test count and the sentence beside it read
  as one phrase.

- **Ten more of the column names real exports write are recognised, so less of a file is
  thrown away.** Open Library's `My Ratings` and `First Publish Year`, BookWyrm's
  `review_content`, Libib's `creators`, `upc_isbn10`, `ean_isbn13`, `completed_date` and
  `length_of`, a bare `completed` beside that last one, and Openreads' `book_format` and its
  `planned` shelf. Two had to go in a position rather than at the end: `length of` stands
  before the bare `length`, which on a LibraryThing export is a shelf dimension, and
  `my ratings` stands with `my rating` rather than after the bare `rating`, which on a site
  publishing an average is the crowd's number. Open Library and BookWyrm are complete on
  names alone; LibraryThing and Libib are not, and Openreads only partly, because those
  files carry things no candidate name can reach. The Libib names are read off that vendor's
  import template rather than off an export, and the importer says so beside them.

- **The CSV importer's column priority is the candidate list's, not the file's.**
  `_build_mapping` iterated the file's headers, so the same two columns in the other order
  gave a different answer: a LibraryThing export's `Length` (`5.12 inches`) stood before
  `Page Count` and a 590 page book imported with 4 pages. The docstring, two comments, the
  same paragraph in `docs/api.md` and a test all stated the rule the code did not follow.
- **One byte that is not UTF-8 no longer re-encodes a whole library.** Encoding is decided a
  byte at a time: the file is read as UTF-8 and a byte that is not is read as cp1252, so a
  handful of MARC-8 bytes cost their own characters instead of every accent in the file. A
  file that really is cp1252 still comes back with its accents.
- **Endpaper's own export survives Endpaper's own importer.** The export writes `My Status`
  and no candidate named it, so an exported library imported back came home unread.
- A MARC `700` naming somebody who wrote the book is read where the record states the role
  in a second `$4` or spells the relator as a URI. An editor who also wrote a chapter,
  `$4=edt $4=aut`, was dropped from the credit line because only the first `$4` was read.
- `classifications.bounded_headings` and `docs/data-model.md` claimed the seven catalogues
  were every source that builds a heading. An uploaded MARC file builds them too.
- **The rule that keeps a digit test from standing in for an ASCII one covers `isalnum`,**
  not only the three digit predicates. Its absence made a live fix invisible to the guard
  written for that exact defect. Every other `str` predicate now carries a recorded reason
  for being out of scope, and a test pins the two together against `dir(str)`.

- `isbn.normalise` kept any Unicode alphanumeric where the browser's copy of the
  same function kept only `0-9A-Za-z`, so the two disagreed about which strings
  are ISBNs. Given `9783161484100` and a trailing Arabic-Indic five, the browser
  answered `9783161484100` and the server answered nothing.
- **A disc is no longer a subject heading.** The German national library writes a content
  type and a carrier type into the same MARC subject fields as a subject, each carrying a
  GND number, so `CD-ROM` and `Hochschulschrift` were stored and filtered as assertions
  about what a book is about. A heading now records what it was asserting, and the book
  page, the filter panel and the public record all say so. Headings already stored say
  nothing, which is honest: the subfield that would have told us was never kept, and they
  are corrected as each book is next enriched.
- A cover URL a member posts is now bounded against what the database stores rather than
  against what arrives. The ORM upgrades `http://` to `https://` on every write, which
  lengthens the value by one, so a 500 character URL was accepted and stored as 501 against
  a 500 character column. Both adding a book and applying enrichment were affected.

- A column change made in the first moment of a cold load was saved under the
  household's columns even in library mode, because the flag that names the
  mode had not arrived yet. The controls that write a per-mode preference are
  now disabled until it has.

- The cataloguer's call number column drew Dewey **and** Library of Congress notations and
  offered one order, a Dewey one, over both. A library shelving by Library of Congress got
  an order written for another scheme, silently. The column now offers each scheme's own
  order and names the one it is reading.
- A Dewey number carrying MARC's segmentation prime (`005.13/3`) filed apart from the same
  heading written `005.133`. The validator accepted the prime without writing its answer
  back, so it reached the column; the filing rule removes it before sorting. Measured, 53
  of 463 live K10plus values carry one, so those rows change key and their neighbours
  change position.
- A classification number carrying a control character was accepted. A NUL is the one that
  mattered: it is not whitespace, so the collapse let it through, and SQLite's string
  functions stop at one where Python's do not, so a single stored value produced two
  different filing keys.
- Five strings on the public catalogue settings page addressed the reader formally while
  the rest of the German interface was informal. They arrived with the wave that built the
  published catalogue and nothing noticed the mix.
- Three German strings opened a sentence with `Sie` about the books, the records and the
  covers. In an interface that also addresses its reader that way, they read as statements
  about the reader: that they are created unconfirmed, arrive unconfirmed, and keep a
  link. Each names its subject now.
- A German string said `ueber` where it meant `über`.

- **Every field a request body carries is bounded.** `BookMatch`, the body of
  `POST /api/books/{id}/enrich/apply`, bounded four of its seventeen fields and left the
  rest open, so a member chose how large a stored value was and how much parsing the
  server did. The sharpest was `series_index`, which had no ceiling at all while
  `GET /api/books/series` computes a range over it: a stored `1e9` is roughly 70 GB and ten
  minutes of work, on every request, for every member. `suggested_tag_ids` bounded each
  entry's value and not the number of entries. The guard is not a per field assertion:
  every field naming a column two request bodies both write must carry the same bound in
  both, which is how this one arrived.
- `BookCreate.language` accepted 16 characters into a `String(10)` column. Narrowed to 10,
  which is what the column has always said and what `importing.py` already truncated to.
  **This narrows what `POST /api/books` accepts**: an 11 to 16 character language now gets
  a 422 where it used to get a 201, and no such value was ever a valid tag or storable on
  an engine that enforces a width.
- `BodySizeLimitMiddleware`'s docstring said a chunked JSON body was bounded by the
  route's own parsing. Neither of its two rules sees such a request and a schema runs only
  after the body is in memory, so nothing bounded it. The docstring now says so.
- The `CATEGORIES_MAX` comment justified itself with a lookup path worst case of nine
  catalogues storing three times the bound. The fold is two records, not nine, because it
  reduces over a tier sliced to `sources.ALWAYS_ASKED`, and both per record figures came
  from the Library of Congress, which is title search only and can never be on that path.
  Driven with every source answering, the real figure is 0.67x the bound. The risk it was
  describing is real for a better reason: five of the six catalogues that can be folded
  cap their subject list not at all, and the fold order is the household's, so two
  uncapped records are reachable from the settings screen.

- An ISBN of Unicode digits that are not ASCII is refused rather than accepted or crashing.
  `str.isdigit()` is true of far more than `0` to `9`, and the two halves failed in
  opposite directions: a superscript two made `GET /api/books/lookup` raise, and an
  Arabic-Indic zero passed the checksum, so `POST /api/books` stored a string the unique
  ISBN constraint could not see as the same book. The tag filter had the first shape on a
  query string. Every digit predicate in the backend is now narrowed to ASCII, and a house
  rule requires it.

- **A catalogue can no longer write a value the columns refuse.** Automatic enrichment
  (`POST /api/books/{id}/enrich`) handed the merge whatever the catalogues answered, while
  its neighbour `POST /api/books/{id}/enrich/apply` refused the identical value with a 422:
  same book, same column, one route apart. The sharp one is a series number, which is a
  stored denial of service rather than an untidy row, because the series view computes a
  range over that column on every request for every member and a stored `1e9` is roughly
  70 GB and ten minutes of it. A value the column cannot hold now costs that one field on
  that one enrichment, logged, and the rest of the record still lands: refusing the whole
  record would report "nothing found" about a book a catalogue did find. Every catalogue
  that answers that route is somebody else's, so this needs a broken or compromised
  upstream rather than a hostile member.

- **A bulk tag action with an absurd id answered 500.** `{"action": "add_tag", "value":
  2**63}` passed the parse, reached the row lookup and raised out of the database driver.
  It is a 404 now, which is what an id no row can carry already got when it merely did not
  exist.

- **A single corrupt series number no longer costs every member the series page.** That
  view lists the gaps in a series, and it worked them out by counting up from one to the
  highest number held, so one row holding a number no member could have typed made it
  build a list millions of entries long on every request. Measured at 14,888,944 bytes
  from a library of one book. Such a row cannot be created through the API and can still
  arrive: a restore writes what the file says, and an instance upgraded from an earlier
  release keeps what its enrichment stored. The gaps below the ceiling are still reported,
  so a library with one bad row still gets the answer it can act on.

- **The refusal that keeps a digitised copy, an audiobook or a disc off a shelf was written
  in German and English**, so it silently did nothing for a catalogue that describes one in
  any other language. It now reads the carrier codes the record itself carries: MARC's
  leader/06, `007` and `008/23` for the four MARC sources, the MODS
  `physicalDescription/form` for the Library of Congress, and the `dc:type` for the BnF.
  Measured over 2,605 live MARC records, 65 that are not physical books passed the old rule
  and 43 of those state no extent at all, so no wording in any language could have reached
  them. The two Dublin Core sources keep a phrase of their own because they carry no code
  to read.

- A K10plus, OeNB or NLG lookup ranked the records for one ISBN on completeness alone and
  applied no not-a-book test, where the DNB lookup always had one. A digitisation is
  usually the fuller record, so it won: measured over 210 live K10plus ISBN lookups, 9
  answered with both kinds and 8 of the 9 returned the digitisation.

- The BnF's printed-only gate accepted any record whose `dc:type` contained `text`, which
  is the Dublin Core type an ebook carries too.

- **The enrichment endpoint's API documentation said a new install "searches all seven"
  catalogues** where the search fan out asks eight, and enumerated a source order that had
  been wrong since the Austrian National Library moved down the default list. FastAPI
  publishes a route docstring as the OpenAPI description, so the wrong number shipped in
  the published schema and in the generated client. The sentence now counts the roster,
  says separately that Google Books answers only once its section is on and a key is in
  force, and no longer enumerates the order. Two comments in the settings store said the
  stored provider row holds "seven entries" where it spells nine.

- **Two published registers rendered as one code block from partway down.** A previous
  wave folded a working draft into `CHANGELOG.md` and `docs/decisions.md` along with
  its own scaffolding, leaving an unclosed fence in each and 42 lines of instructions
  addressed to a main session in the second. Everything below the fence was code on
  GitHub and nothing failed, because no test read a Markdown file for its shape. A house
  rule now counts the fences in every Markdown file the repository versions, and a
  second guard derives the published set from the publish gate's own strip list and fails
  when the walk stops covering it.
- A book catalogue can no longer write a value the database column cannot hold. Refreshing
  a book's metadata wrote nine fields straight from the catalogue's answer with no ceiling
  on eight of them; a value too wide now loses that one field and the refresh keeps
  everything else.
- Scanning an ISBN whose catalogue record carries a very long description no longer fails
  with a server error.
- Importing a MARC file with a very long title still cuts the title to fit rather than
  dropping the book, which is the right answer for a file you uploaded yourself and the
  wrong one for a catalogue's guess about a book you already own.
- The 409 raised when no catalogue can answer named the ISBN path from both title search
  routes. A library running only the Czech National Library, which answers an ISBN and
  answers no title search, was refused a title search by being told nothing could look up
  an ISBN.
- `docs/decisions.md` said "Six of the eight sources publish a carrier vocabulary" where
  the backend reaches its not-a-book test from seven sources and five of those state a
  carrier in codes. Five of seven, and the sentence's own list already named five.
- The same register justified rejecting a blanket scan with a figure that had already
  moved twice. It no longer restates a number the guard's own docstring recomputes.

## v0.12.0

_2026-08-31_

### Added

- **The Czech National Library** is asked about a book by ISBN. Of 50 Czech
  ISBNs the rest of the chain answers 10 between them and this one answers 49.
  It is on by default and can be moved or switched off in Settings, Catalogue
  sources.
- **It is asked about an ISBN and never about a title**, which is the server's
  doing rather than a choice: it returns one filled in record per reply whatever
  is asked for, so offering ten search results would mean ten separate requests
  to a catalogue somebody else pays to run. A scan wants one record and gets one.
- **The National Library of Greece** is asked about a book, on an ISBN lookup and
  on a title search. It is the Greek legal deposit catalogue, so it holds the
  domestic edition under the domestic ISBN, which is the case the rest of the
  chain missed: of 50 Greek ISBNs, the other free sources answer 8 between them
  and this one answers 37. It is on by default and can be moved or switched off
  in Settings, Catalogue sources.
- **An email address can be given while an account is being created**, and every
  account can now reach the place to set one. The registration form asks for it,
  optionally, and so does the **test accounts** form in Settings, Data, which is
  the only place an admin creates an account here. An address left empty is still
  empty: nothing about an account without one has changed, and nothing is sent to
  it yet.
- **A member is told when they have no address**, rather than shown an empty box
  that reads the same as a field which failed to load. An admin scanning the
  member list for the row whose reminders go nowhere reads "None set." instead of
  looking for the box that happens to be blank.
- **A member whose account came from a directory is told the directory did not
  supply an address, and that this one is theirs to fill in.** Those accounts
  appear at a first sign in with nobody filling in a form, so nobody had ever
  asked them for one, and the field looked identical to a local account that had
  chosen not to give one.
- **MARC21 import and export**, in library mode. A MARCXML file another library
  exported can be read at Settings, Your library, Take a catalogue across, and
  the whole shelf can be written back out from the export menu. Records are
  matched on ISBN, then on author and title together, so importing the same file
  twice fills gaps rather than doubling the catalogue. The preview says how many
  records the file holds, how many this app can store and how many are already
  on the shelf, before anything is written.
- The export carries the **classifications**, which is the half another
  institution shelves by: `082` for Dewey, `050` for a Library of Congress call
  number, `650` with `$0` and `$2` for a GND or LCSH heading.
- `GET /api/settings/features` now reports `library_mode`, so a client with no
  admin session can tell whether to offer any of this.
- **The cataloguer's column set.** In library mode the table view offers two
  columns a household has no use for: a call number, and the published subject
  headings. The household's columns about the object and the reader are turned
  off by default and can be turned back on. Which columns are drawn is now
  chosen from a picker above the table and remembered separately for each mode,
  so switching library mode on and off does not rearrange anybody's catalogue.
  The call number sorts by the Dewey number rather than by the text in the cell.
- A bound on `description`, `models.DESCRIPTION_MAX`. It had none anywhere:
  `POST /api/books` accepted a 200,000 character description with a 201, and
  `description` is on the listing payload, so one oversized value was paid for
  on every page of every list.

### Fixed

- **A book whose catalogue record qualifies its ISBN was reported as not found.**
  MARC lets a record note the binding, the volume, the price or the format beside
  an ISBN, and this app read every such note as a cross reference to a different
  edition and refused the record. That was right for the one German catalogue it
  was written against and wrong beside it: measured over the same 500 ISBNs the
  source order is derived from, it was refusing 51 records that K10plus and the
  Austrian National Library already held. **Most of them are German language
  publishing**, 21 Austrian and 14 German of the 51, with 7 Spanish, 5 Italian,
  2 Brazilian, 1 Greek and 1 Uruguayan: the rule was written for those
  catalogues and was costing them most. A record now keeps the old rule where it
  names its own ISBN plainly as well, and drops it where a qualified entry is the
  only identifier the record has. The MARC importer read the same rule, so a
  catalogue file imported by hand lost those ISBNs too.

### Changed

- The default catalogue order asks Open Library before the Austrian National
  Library. The fallback list is asked one source at a time and stops at the
  first hit, so it is ordered by how often a source answers a book the leading
  pair missed. **Re-measured for this release**, with the Greek catalogue in the
  list and the qualified ISBN fix in place: of the 279 such ISBNs in 500, Open
  Library answers 83, the National Library of Greece 34 and the ÖNB 1, and the
  order is those three. The figures this entry carried a week ago, 297, 96 and
  2, were the same measurement before either change. Nothing changes for a
  library that has set its own order.
- The duplicate finder and the importers now compute one identity key
  (`importing.identity_key`) rather than two. The CSV importer's title only
  fallback is unchanged; MARC never matches on a title alone.
- `GET /api/books` now has its statement count pinned exactly, at 11, over two
  page lengths. It was a measurement in a docstring that nothing checked.

---

### Added

- **A provider list in Settings, Catalogue sources.** Every catalogue this build
  can ask is listed, with a switch and a position. Off means not asked, on every
  path that reaches it. The order is the order they are asked in: on an ISBN
  lookup the top two are asked together and the rest one at a time, and on a
  title search every enabled source goes out at once. A new install asks exactly
  what it asked before, so nothing changes until somebody moves something.

### Fixed

- **Every book listing loaded its tags twice.** `Loading.SERIALISED` fetched
  `Book.tags` and `books_to_out` fetched them again a moment later, so one
  statement per request bought nothing on the app's busiest read path. The
  shelf side is gone: `GET /api/books` costs 11 SELECTs where it cost 12, at 5
  books and at 25, and the routes that read the shelf twice in one request
  (`/api/books/{id}/copies`, `POST /api/books/{id}/restore`) drop two each.

---

- **Google Books was asked with the feature switched off.** Two of the six call
  sites that reach a catalogue passed the API key without consulting
  `google_books_enabled`, so scanning a barcode and refreshing a record both
  sent the ISBN to Google with the feature off, and with no key stored they sent
  it anonymously rather than not at all. Both switches are now conjoined in one
  place and every call site inherits it.
- **A request with every catalogue switched off said the book did not exist.**
  All four routes that reach a catalogue now answer 409 naming the setting,
  rather than a 404 that was a claim about the book made by an app that had
  asked nobody, or an empty result page that reads the same way.
- **Turning Google Books off left the records it had already supplied in the
  lookup cache for another day.** Every write that changes which catalogues are
  asked now drops it: the provider list, the Google Books switch and the Google
  Books key.

**Classifications are shown, filtered and sorted.** The catalogues have been
supplying Dewey numbers, Library of Congress call numbers and subject headings
for a while, and the app stored every one of them and displayed none. A book now
shows the headings it carries, each with the scheme named, because `004` is
computing in Dewey and is not a Library of Congress call number at all. Every one
is a link that narrows the library to the books sharing it.

The library gains a classification filter beside the tag filter, with counts: the
subject headings and numbers in the collection, and the Dewey shelf as its 100
divisions. It is deliberately a separate control rather than more chips in the tag
panel, because a tag is this library's own word and a heading is a published
scheme's, and flattening the two is what the store was built to avoid.

Books can also be ordered by Dewey number, with the unclassified last. Only Dewey,
because only Dewey sorts: a Library of Congress call number puts `BF75` before
`BF575` on a real shelf and text order reverses them.


**The Back and Upload Cover buttons on a book were unreadable in dark mode.** Both
painted their pill with the top surface token and their label with a dark mode
ink. That token is the one surface no palette and no mode redefines, so the label
moved and the pill did not: light text on a white pill, measured at 1.26:1 against
the 4.5:1 needed. They are the shared button now, which states the fill and the
foreground together, at 14.25:1 in light and 15.79:1 in dark. They also gained the
press state, the standard height and an icon in place of an arrow glyph, which
takes the spoken label from "arrow Back" to "Back".

## v0.11.0

_2026-08-29_

**Internal: the privacy rule now covers the tables that hang off a book.** A book
can be private, and one function decides who may see which books. That rule is
enforced by a test which reads the source of every backend file, and it only
noticed queries naming a book directly. A query over a book's classifications,
custom field values or tags names no book at all, so a page listing every Dewey
number in the library with a count would have included numbers from other
people's private books, and nothing would have failed.

The test now covers those tables. It reports every read of them and judges none:
which statements are safe is written down by hand, ten of them, each with a
reason. Which tables belong to a book is read from the schema rather than listed,
so a new one is covered the day it is added.

**Confirming an author's GND number now stores the other identifiers that come
with it.** The same authority record already carried an ISNI, an LCNAF number, a
VIAF cluster and a Wikidata item on every lookup; all four were shown once and
dropped. They are now kept, so an author has a stable identity outside the German
catalogue as well as inside it. Confirming an identifier answers with everything
it wrote, rather than with the one row.

**An identifier the two authority files disagree about is shown and never
stored.** A disagreement means they point at different records, and storing
either side would be resolution by precedence, which this feature refuses to do
anywhere. The conflict is reported beside the identifier instead. The two files
are now compared on ISNI as well as on the Wikidata item and the VIAF cluster.

**Internal: no test can reach the internet.** Existing tests began making real
requests to lobid the moment the confirmation endpoint made one, and nothing in
the suite would have said so.

**Internal: Settings is a route tree.** Six sections, each a heading and a line
saying what it routes to, with a page of its own behind it. A section only an
admin can use is not offered to a member, and still refuses them if they follow a
link to it directly.

**Author identifiers for six national libraries.** Confirming a GND number now
also stores the author's number in the national libraries of Brazil, Argentina,
Spain, Portugal, Italy and Chile. A GND record's own cross references carry ISNI,
the Library of Congress number, the VIAF cluster and Wikidata, and no national
file at all; the VIAF cluster that record names carries all six. `AuthorityScheme`
grows from five members to eleven, in one migration.

**VIAF is read as an enrichment and never as an entry point.** A lookup is
unchanged and costs nothing extra: it still asks lobid and Wikidata only. A
confirmation asks VIAF for the national identifiers, and only then. The cluster is
verified against the identifier that was confirmed rather than trusted, so a
cluster that does not name the same GND record back is discarded.

**Internal: a refusal test that had gone vacuous twice.** The check that the
scheme constraint rejects an unknown scheme used `viaf` until `viaf` became a
member, then `blbnb` until `blbnb` became one on the same day. It now uses a
classification scheme, which cannot become a person's scheme, and a new test pins
the two enums' overlap so the next widening cannot quietly disarm it.

**Overdue reminders in the app.** A fourth reminder channel beside the webhook,
mail and Telegram, and the only one that needs nothing obtained first: no receiver
to run, no SMTP account, no bot token. A banner on the library page says how many
of your loans are overdue and links to the list. It is on to begin with, unlike
the three that send catalogue content outward, because a household that has
configured nothing being told nothing is the problem the reminder feature was
filed to solve.

It is the one channel with a reader, so it is the one that can carry a member's
own private books: each person sees the overdue loans they lent or borrowed, an
admin sees every overdue loan on their shelf, and neither can reach a private book
somebody else added.

**It switches itself on for an existing install**, not only for a fresh one: the
default applies to a settings row nobody has written, and no household has written
this one. A library that upgrades will find the banner there without having asked
for it. That is intended rather than an oversight, since the channel sends nothing
outward and discloses nothing a member could not already see, but it is a change
to a running installation and it is said here rather than discovered.

**A reminder channel that has stopped working now says so.** Each run records what
every channel did, so a failure survives the run that produced it. The lending
settings screen shows the standing record under each switch: never run, working,
failed once, or not working since a date with the number of attempts. A channel
failing for a day is also called out on the library page.

The bar for that banner is deliberately high, because a notice that cannot tell a
network blip from a broken configuration is one people switch off. A refusal the
app made itself, a missing address or a setting it will not use, is reported at
once, since nothing was dialled and nothing will work until somebody changes it. A
destination that could not be reached is reported only after 24 hours and at least
two consecutive failures. Any write to a channel's own settings clears its record,
so repairing a bot token is what makes the notice go, and nothing else clears one.

**Internal: the image now carries YAZ, and the compile does not run on every
build.** National library catalogues speak Z39.50, and reaching them needs a client
library that Alpine does not package. It is compiled from source in a build stage
and the shipped image takes the library and one diagnostic binary, about 11 MB in
all. The compile takes a minute, and it runs when the YAZ version, the tarball it
was built from, the base image or the build recipe changes, rather than on every
push. The tree carries a stamp naming all four, and both the build stage and the
runtime stage check it, so a prebuilt tree that does not match is recompiled or
refused rather than shipped. Nothing in the application calls it yet.

**An email address per member.** A reminder can be addressed to the borrower rather
than only to the household mailbox. A member sets their own under Settings, Your
account; an admin sets anybody's on the same screen. **Nothing sends to it yet**:
overdue mail still goes to the household mailbox, and a member with no address is what
every row is on upgrade, so the column changes no behaviour until somebody fills a
field in.

**`LDAP_EMAIL_ATTRIBUTE` and `PROXY_EMAIL_HEADER`, both empty by default.** Set either
and the directory owns each member's address: it is re-applied at every sign in, exactly
as admin status already is, and the field becomes read only in the app. Left empty, the
directory is not asked and a member's own address is never overwritten. With the shipped
defaults an LDAP deployment's search asks for exactly what it asked for before.
**Turning either on clears the stored address of any member the directory has none for**,
and the field is read only from then on, so populate the directory first.

**A public catalogue, off by default and behind two switches.** Library mode changes
what a cataloguer sees and publishes nothing; publishing is a second, separate decision.
A publish switch left on while library mode is off is treated as off by the server, so
turning library mode back off cannot leave a catalogue public. Both are runtime settings
rather than environment variables, because an environment variable takes a redeploy to
correct.

**`GET /api/public/books` and `GET /api/public/books/{id}`** are the first routes in this
application reachable without a session: search and one item record, and nothing else.
Rate limited at 120 requests a minute, and `noindex` until indexing is separately
allowed. **`/robots.txt`** is generated from the same switches: disallow everything until
a catalogue is both published and allowed to be indexed, then allow the catalogue paths
and nothing else.

**`docs/featurelist.md` no longer says "No public catalogue. Nothing is readable without
a session."** That sentence was rewritten in the same commit as the code that made it
false, and `README.md` with it.

**A Wikipedia button on an author card, where the shelf knows who the author is.** An
author you have identified against an authority file now carries a second button beside
"Show these books": the Wikipedia W, linking out to the article about them. It opens in
the language you are reading the app in; where no article exists in that language it
falls back to the other one, then to any language at all, on the grounds that a page you
cannot read is still about the right person and beats no page. Where Wikipedia has
nothing, or cannot be reached, it links to the Wikidata entry instead, so the button
never leads nowhere.

**It appears only for an author whose identity has been confirmed**, which is what makes
it safe rather than merely available: two different writers share the name Robert Louis
Stevenson in the German authority file, and a biography of the wrong one is worse than
none. Nothing is stored, nothing is fetched but the list of which language editions
exist, and no biography or portrait is read.

**A second route to the six national library numbers, for when VIAF is down.** Those six
reach this library through a VIAF cluster, and until now that was the only route: an
outage there cost every one of them. Wikidata carries the same six and is now asked for
them when VIAF produces no cluster. One source answers per confirmation, never both, so
the two can never disagree and nothing changes on the ordinary path.

**Internal: a national number Wikidata states twice is dropped rather than picked from.**
The same rule already applied to a VIAF cluster naming one file twice. It is not a corner
case: 4,955 people on Wikidata carry more than one Spanish national number, and Cervantes
carries eight Argentine ones. A statement Wikidata has marked deprecated, which means it
knows the value is wrong, is not read at all.

**Internal: a Z39.50 transport**, a second door outward beside the HTTP one, bounded in
bytes and in time by construction. **Nothing asks a Z39.50 target during a lookup yet**
and the source chain is unchanged. It exists so that adding a national library catalogue
is a mapping rather than a protocol.

**Internal: `mailer.looks_like_address` accepted a trailing newline**, because it was
anchored with `$` under `match` and `$` matches before a final newline; it also accepted
NUL, ESC and every other C0 control, because its character class excluded only whitespace
and five punctuation characters. It is the rule the household recipient list, the sender
address and now the member address all check against, and four docstrings called it the
header injection control. Nothing was exploitable, because four independent `.strip()`
calls stood in front of it. It is `fullmatch` plus a Unicode category test now, and it is
tested with none of those callers in front of it.

**Six more wallpapers, and each family goes from five to eight.** Three more William
Morris repeats, Trellis (1862), Marigold (1875) and Jasmine (1872), and three more
decorated papers: Shippo, the Japanese linked circles; Meander, the Greek fret; and
Curl, the marbler's snail, which is Nonpareil worked a second time with a stylus. None
of them is an image: a wallpaper here is a rule that generates a tile, so a new one
costs a few kilobytes and takes its colours from whichever palette is in force.

What each reproduces, and on what basis it is free to reproduce, is tabulated in
`docs/theming.md`. The short version is that Morris died in 1896 and his firm's chief
designer in 1932, the eight paper traditions are geometric constructions with no author
at all, and nothing here is traced from anybody's photograph of anything.

**Three more palettes, taking the picker from seven to ten.** Kanagawa, Tokyo Night and
Ayu, each a port of a published scheme rather than an invention, each MIT licensed and
credited on the screen that offers it. Kanagawa is the fourth palette whose upstream names
both of its members, after Catppuccin, Rose Pine and Everforest, so the picker says Lotus
in light and Wave in dark; Tokyo Night and Ayu each publish a third theme with a name of its own, Storm
and Mirage, and neither of those is what is ported, so neither prints a member name rather
than printing one for a theme this app does not ship.

Every one of the six new blocks was generated to the same contrast contract the
seven existing palettes hold, and measured against it rather than eyeballed: body text at
7:1 on the card, the muted rungs at 4.5, the focus ring at 3.0, and the dark body ink
inside the anti glare band. `text-green-800`, the one raw Tailwind hue this app holds to a
floor at a call site, still clears on all ten; the darkest card of the ten is now Tokyo
Night's rather than Nord's and it holds there by 1.28.

**Overdue loans have their own page.** The library page keeps the reminder, which is a
count and a link, and the list of what is actually late has moved to a page of its own at
`/loans/overdue`, with the reminder channels' standing state beside it. A household
wanting to know whether a borrower was told had to look under a switch in Lending
settings; it is now on the screen the books are on.

**The overdue list and the count beside it now agree.** The banner counts the loans this
member is party to, and the loans page it used to link to shows every loan over a book
they can see, so the link handed some readers a screen with more rows on it than the
sentence they had just read. The new page asks an endpoint that applies the banner's own
rule.

**An overdue loan is visibly overdue on the loans page.** It stays in the list, and it
carries an edge bar as well as the badge that names the date the book was due.

**The loans page nudge counts the same loans the page it opens will list.** It counted a
wider set, so for most people it named a number the next screen disagreed with, and with
the reminder switched off it offered a page that had nothing on it.

**The channel panel no longer says where the loans appear.** It reports on channels that
send outward and knows nothing about the in app reminder's switch, so with that switch off
it promised the loans appeared on a page that was saying the opposite three lines below.

**Internal: the delivery status says what it can support and no more.** The health record
is written once per channel per run and holds no loan id, so no screen can say a
particular borrower was or was not told. The overdue page's note says that in as many
words, and a test pins the note to the lines it qualifies in both languages.

**The overdue page says so when it is showing you part of the list.** It asks for fifty
loans and the count beside the title counts all of them, so a household with more than
fifty overdue books saw a number the list disagreed with and no way to reach the rest.
It now names how many of how many are on screen.

**The overdue banners no longer call somebody else's loan yours.** An admin sees every
overdue loan in the household, so "{count} of your loans are overdue" was false for the
one reader who sees the most. Both banners now say the loans need chasing without saying
whose they are.

**Internal: two loan routes each made one database query per request that fetched
something already fetched.** Both listed a book's tags eagerly, and the serialiser loads
those tags for every book on the page regardless, so the work was thrown away. Removed
from both, measured at one statement fewer whether the page holds three loans or ten.

## v0.10.1

_2026-08-27_

**v0.10.0 was tagged and never published**, so this is that release plus the one
change that lets it ship. `verify:image` refused the image over a fixed openssl
advisory and skipped all three publish jobs, which is the gate working: nothing
went to Docker Hub. The cause was that the image build cached the layer which
upgrades the base system's packages, so the upgrade had not actually run against
the current package index for some time. The cache is now bounded and the
upgrade runs again. No application code differs between the two.

Everything below shipped as part of this release.

## v0.10.0

_2026-08-27_

**Added: the Austrian National Library is now one of the catalogues a lookup asks.**
An ISBN that the German National Library and K10plus both miss is put to the
ÖNB before the slower fallbacks, and a title search asks it alongside the other
six. Its records carry the same Dewey numbers and GND subject headings a DNB
record does, so confirming one enriches a book the same way. Metadata from it is
published under CC0.

It is a fallback rather than a first choice because that is what the measurement
supported: over 50 ISBNs from ten Austrian presses, the ÖNB held all 50, the DNB
47 and K10plus 39, and 3 were held by the ÖNB and by neither of the German pair.
Six percent is worth a request that costs nothing when the German pair answer.

**Fixed: titles from the ÖNB no longer arrive with the cataloguer's sorting brackets.**
MARC brackets a leading article so a catalogue can file `Die Klavierspielerin`
under K. Most catalogues use two invisible control characters for it and the ÖNB
uses `<<` and `>>`, so one title in seven would have reached the shelf reading
`<<Die>> Klavierspielerin`. It is also used inside personal names, so
`Einem, Gottfried <<von>>` was affected too.

**Fixed: a journal article is no longer offered as a book.** Over half of what an ÖNB
title search returns is articles and book chapters rather than whole
publications, and they have a title, an author and a year like anything else.
They are now recognised and dropped.

**Fixed: a catalogue record with an absurd page count no longer breaks the
whole search.** One record whose page count ran to more than 4,300 digits turned both
an ISBN lookup and a title search into a server error, for every catalogue at
once, rather than costing that one record. Found while adding the new
catalogue; it affected all of them and had been there for some time. A page
count outside the range a book can have is now ignored, and the record is kept
with everything else it carries.

**Internal: author authority identifiers, as an API change.** Nothing renders any
of this yet, so these are the endpoints rather than a screen.

- Author authority identifiers. The German National Library sends each author's
  GND number in its catalogue records and Endpaper was discarding it; it is
  stored now, on a refresh or an enrichment matched by the book's own ISBN.
- A new read, `GET /api/books/authors/authority`, answers with what the GND and
  Wikidata hold for an author: the authority's own spelling, dates, a one line
  description, and cross references. Where an identifier is already held it
  resolves that number; otherwise it searches by name and returns candidates.
  `q` retypes the name to search for.
- `POST` and `DELETE` on `/api/books/authors/identifiers` confirm a candidate
  and remove a wrong identifier. There is no verb that changes one: correcting
  it is a delete, and a re-import may write it again.
- Every identifier records whether a catalogue asserted it or a person chose it.
- Disagreements are reported rather than resolved: between two spellings merged
  into one author, between the two authority files, and between a catalogue and
  a value already held, which now comes back on the refresh that caused it
  instead of going to the log.

**Added: the predefined tags are shown in your own language.** The tags a new library
starts with are now translated, and German is the first language they exist in. A tag you
have renamed is left exactly as you typed it and stays that way: renaming a tag is how you
tell the app you want your own word for it, and there is no way to end up with a name you
did not choose showing over one you did. Tags you invented were never translated and still
are not.

**Fixed: a catalogue answering with an enormous record could stall every search at once.**
A response crafted to repeat one book thousands of times, with a single entry carrying
thousands of subjects, made the merge re-read that entry once per repeat. Measured at the
worst shape that fits inside the response size limit, that was over thirty seconds during
which nobody else's search would run. Repeats are now folded once, when the record is
built, and the time no longer depends on how much the record carries.

**Fixed: a book only Google Books knew about was refreshed without its page count, its
language or its Google id.** The fallback lookup dropped them on the way out of the source.
The same omission was found and fixed for Open Library on 2026-08-24.

**Internal: one type now carries every catalogue's answer.** Six source adapters used to
hand their answer across the seam as a dictionary, in two different shapes, with two
functions existing only to convert between them and one of those living in a route handler.
`backend/catalogue.py` replaces both with a `Record`. Folding a repeated heading, filling a
caption from whichever source has one, and treating an empty list as an absence rather than
as an answer were three rules spread across three sites; each is now one rule applied where
the record is built. Adding a catalogue is a mapping rather than a new dialect of keys for
every consumer to guess at. No behaviour change on the shelf.

**Added: a library can define its own fields on a book.** Name a field once, say
whether it holds text or a web link, and every book can carry a value for it. A link
field renders as a link out to another system, which is what this was built for: a
book's page in a calibre-web instance. Renaming a field keeps every value under it.
Deleting one takes them all and is admin only.

A link is only ever offered when the address stored is the address a browser will
visit. Some characters look like a full stop to a reader and are read as one by a
browser without being one: an address using them is rewritten so the words and the
destination match, and one that cannot be reconciled is shown as plain text rather
than as something clickable that goes somewhere else.

**Added: overdue reminders can now be sent by email and to a Telegram chat.** Until now
they went to a webhook only, which meant somebody in the household had to build a receiver
before the feature did anything, and most had none. Email works for anybody with a mailbox,
and Telegram needs a bot and a chat rather than a service of your own. The webhook is
unchanged and keeps working. Switch on as many of the three as you like: they all carry the
same list, and any one of them getting through counts as the loan having been chased.
Private books are left out of all three, exactly as they always were on the webhook, and
the count of what was held back is now reported for each channel rather than once for the
run. "Send now" reports one line per channel, so a run that reached the chat and not the
webhook no longer reads as a clean send.

Mail and Telegram are configured in Settings, under Mail and chat reminders. The
credentials can instead come from the deployment, through the seven standard `MAIL_*`
variables plus `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`; where one is set it wins, the
field is fixed in Settings, and the app refuses to store a value beside it that nothing
would read. Neither secret is ever sent back to a browser in full. Certificates are always
checked and there is no setting that relaxes that; a mail password configured with no
encryption is refused rather than sent in the clear. `MAIL_DEBUG` is deliberately not
honoured, because Python writes the password exchange to the log under it.

**Fixed: a catalogue could stop a search working, or use this server to reach somewhere
else.** Records are fetched from six third party catalogues. A reply that was much larger
than any real record could exhaust the server's memory, one that redirected could send it to
an address of the sender's choosing, and one that redirected to a malformed address took the
whole search down instead of dropping that one source. Replies are now capped, redirects are
followed only back to the same catalogue, and a bad one costs that catalogue its own results
and nothing else. The reminder webhook no longer reads the reply it is sent.

**Fixed: a spreadsheet holding two rows for the same book could abandon the whole
import.** One row carrying a rating and another carrying a reading status, for a book
the library already had, ended the import with nothing written and no explanation. It
now applies both rows.

**Fixed: some changes did not reach the library grid until you left the page and came
back.** Merging two authors, returning a loan, and several edits made from a book's own
page updated everything except the grid itself, because the instruction to refresh it
named the wrong thing. The grid caught up on its own within thirty seconds of leaving
and returning, which is why this looked like slowness rather than a fault.

**Changed: editing a book no longer reloads everything else on screen.** A write used
to throw away the whole cache, so a page showing ten things fetched all ten again. It
now refreshes what the change actually affected: ten requests down to five for a tag
change, and to two for an ordinary edit. Confirming a book you found by searching no
longer repeats the search, which on the metadata sources is a billed request.

**Internal: one module now owns the reading record.** `backend/reading.py` is the only
place that reads or writes what you have read, what you are reading, your rating and
your dates. Those rules were spelled out at eight call sites, each carrying the same
rule that a reading record is yours and not the library's. Nothing about what anybody
sees has changed.

**Changed: two shelves whose names differ only in case are now one shelf, and an
upgrade merges any pair a library already has.** A library that had both "Ästhetik"
and "ästhetik" had two shelves nothing downstream could tell apart, because the rule
that keeps one name per collection compared only the twenty six plain English letters
and left every accented one alone. It now compares every letter, so the pair cannot be
made again. Where one already exists, the upgrade keeps the older of the two shelves,
moves every book from the newer one onto it, and writes both spellings into the log.
No book is deleted and none is left unfiled. Merging two shelves cannot be undone.

Restoring a backup does the opposite and says so. An old backup holding such a pair
is refused, naming both spellings, rather than merged quietly: an upgrade cannot ask
anybody anything, but somebody restoring a file can be told what is wrong with it and
where to fix it.

**Fixed: a name starting with an accented letter sorted after every other name.**
A collection called "Ästhetik" or an author called "Émile Zola" was filed below
"Zebra" rather than beside "A" and "E", because the database compares letters by
their number and an accented letter's number is above every plain one. Collections,
tags, series and the author index are now ordered by the browser, in the language
the app is set to.

**Internal: one module now owns every book query.** `backend/shelf.py` is the only
place that applies the privacy rule, so a listing, a count, an index or an export
is scoped to what a member may see by how it is built rather than by remembering a
filter. Nothing about what anybody sees has changed; the rule it enforces is the
same one, enforced in one place instead of twenty four.

**Fixed: a backup did not include the author merges, so restoring one split
every merged author back into its spellings.** The books themselves were always
intact, which is why nothing looked wrong: a merge records a decision and never
rewrites a book. Backups taken from now on carry the decisions. An older archive
restores with none, which is the state it was written in.

**Fixed: some pages could leave the server holding on to memory it never freed.**
Every "not found" answer from the cover, book and author routes kept a little
state alive for the lifetime of the process. Nothing was exposed and nothing was
lost; a busy library would have seen memory climb slowly.

**Internal: the library's filters have one owner, and the two sides are now checked
against each other.** Reading them out of a link and turning them into a request were
written in different places, and nothing said they described the same set of filters.
They do, and a test proves it against the API's own schema from now on. Nothing about
what the filters do has changed.

**Fixed: importing a library export could fail completely if one of its shelf
names was not plain English.** A shelf called "Ästhetik" that already existed as
a tag made the whole import stop and write nothing, every time, with no useful
message. Nothing was lost, but nothing arrived either.

**Fixed: the import preview had no rate limit**, although the documentation said
it did. Reading a large file is the expensive half, so it is now limited
together with the import itself.

**Internal: applying an import has one owner too.** The code that reads a parsed
export and writes it into the library moved out of the request handler. Nothing
about importing behaves differently.

**Internal: author identity has one owner too.** The rules for deciding that two
spellings are one person were already in their own module and were already pure;
everything the database knew about it was in a route handler. Both halves now sit
together. Nothing about merging, undoing a merge or filtering by an author has
changed.

## v0.9.0

_2026-08-26_

**Classification review.** Metadata refresh and automatic enrichment now update scalar
facts only. Choosing a catalogue record shows its Classifications first, then adds the
selected evidence to the book.

**Endpaper is for libraries and archives too, and now says so.** It was always
usable by a small library, and every page described it as a household tool, which
told the wrong half of its audience it was not for them. The description is now "a
self-hosted catalogue for the books you share", built for a household's shelves and
for the library or archive that has outgrown a spreadsheet.

Nothing about how it behaves has changed. The features a library needs are still
being built, and the pages say only what has actually shipped.

Two interface labels read better as a result: "Household tags" is now "Your tags",
and the German text no longer assumes the people sharing a catalogue live together.

## v0.8.0

_2026-08-25_

A larger refactor of UI elements, naming conventions, documentation and
presentation style.

The `:latest` image also reports its version again. It read `unknown` between
releases, and `:latest` is what most self-hosters run, so the version was
missing on every day that was not a release day. It now names the release it
descends from. Tagged releases were never affected.

## v0.7.0

_2026-08-24_

**Library of Congress subject headings.** A title search now brings back what a
cataloguer said the book is about, in the Library of Congress's own controlled
vocabulary: `Computer programming`, `Software architecture`,
`Computer software -- Development`. They ride along on the record the search
already fetched, so nothing got slower and no new service is involved. Measured
over 900 live records: 85% carry at least one.

They are kept whole, subdivisions included, because `Computer software` and
`Computer software -- Development` are two different headings with two different
sets of books under them. Nothing displays them yet.

**The About card carries the README's badges.** Version, licence and source, at
the top of the card at the foot of Settings, where the version and a source link
used to sit as a sentence. They are drawn rather than fetched: no shields.io and
no image at all, so they take the colours of whichever palette you chose, they
render with the app installed and offline, and opening Settings tells no outside
service that your server exists.

**Classifications are stored whole.** A catalogue heading is a scheme, a number
and a caption: `GND`, `4203576-4`, `Schatz`. The number used to be stripped off
at parse time so the caption could substring match a tag by name, which threw
away the only half that means the same in two languages.

**Which is why German records now suggest tags at all.** Measured against the
DNB over ten German ISBNs: eight carried a DDC heading, and not one of the eight
captions matched any of the 105 built in tag names, because every caption was
German. Dewey `830` now suggests Fiction and `004` suggests Computing, through
a mapping of the 100 published Dewey divisions that reads the number and never
the words. Which is just as well, because the catalogues send the number
without any words at all.

**It stays a suggestion.** The suggested tags arrive ticked on the add form and
nothing is written until you press the button, so an unwanted one is one click
away rather than something to find and undo later. Tags are a small curated list
the household chooses from, and one nobody chose cannot later be told apart from
one they did.

**German records come back with proper subject headings.** The German National
Library is now read in the full catalogue format rather than the summary one it
was asked for before, and the difference is what the summary left out: the
subject headings a librarian assigned, each with the identifier that names it in
the national authority file. A book about a treasure hunt in Samoa arrives filed
under Schatz and Samoainseln rather than under nothing.

**And it fixed things nobody had noticed.** Records for older books had the
translator credit sitting inside the title. An edited volume had no author at
all. German umlauts arrived in a form that looks identical on screen and counts
as a different word, which was enough to file one author under two spellings.
Titles beginning with an article carried two invisible control characters, and
one carried a stray double space. Page counts now arrive on 71 of 74 records
where they used to arrive on 50.

**A well catalogued book no longer disappears from search.** A search result
carrying more subject headings than a book is allowed to keep was being thrown
away whole rather than trimmed. It now keeps the eight that matter most, and
the classification a tag suggestion reads is the one that survives.

**"Other editions of this book" now means it.** The picker used to search
every catalogue for the title and author, which is a good guess. It now asks
Open Library for the printings it has merged under the same work, with the
book's own ISBN, and puts those first: a donation in an unfamiliar printing is
matched against the actual list of printings rather than against whatever a
search returned. Editions in another language are left out, because a
translation cannot tell you what your copy's page count is.

**Open Library answers with far more than it used to.** It is read as three
records rather than one, and across 35 books that means subjects on 28 of them
rather than 16, a page count on 20 rather than none, a language on 27 rather
than none, and a Dewey or Library of Congress number on 12 rather than none. It
costs a tenth of a second.

**A DVD is no longer offered as a book.** A scanned identifier that names a
disc is refused rather than catalogued; an ebook edition of a book you are
holding is still offered, because it is the same book.

**A third way to look at the library.** Beside the covers and the table there
is now a list: one dense row per book, a tiny cover, and the title, author,
series, year and reading status beside it, with a marker when the book is out on
loan or nobody has confirmed you own it. It is for the case the other two are
bad at, which is finding a book you know you own without reading twenty one
columns or scrolling past forty covers. Your choice is remembered in your
browser, as it already was.

**Suggested tags stop reading a word inside another word.** "Software
engineering" used to suggest **War** and "thoughtcrime" used to suggest
**Crime**, and since suggestions arrive ticked, those got written unless you
noticed. Measured over 22 books, 12 of 32 suggestions were wrong that way, and
on German records every single one was. It costs one real suggestion: a book
filed under "fiction classics" no longer offers **Classic**, because the tag is
singular and the subject is not.

**Headless.** `SERVE_FRONTEND=false` runs the API without mounting the compiled
frontend, for a host that has no reader to serve a page to. One image and one
flag: the built files stay on disk, unused. With it set, a path outside the API
is a plain 404 rather than the app shell, which is correct, because a host
serving no frontend has no client routes for the shell to rescue.

**Settings folds.** Eleven cards, the same disclosure and the same per device
memory the book page uses, against a fixed rule: a card that answers "what is
this set to" arrives open, a card that starts a job (import, cover backfill,
overdue reminders, test accounts, backup) arrives closed. Your own choice wins
after that, and is remembered per card.

**An About card** at the foot of Settings: the version you are running, a link
to the source, and one sentence asking whether you would like to buy the author
a coffee. The Ko-fi button is served from your own deployment, so opening
Settings tells Ko-fi nothing.

**Funding links**, in `README.md`, on the Docker Hub page and in that one
sentence. The money is for running a shared relay. It is not a paid tier and no
feature sits behind it.

**The version on that card is now the tag you released**, derived at build time
rather than typed into a file first. Nothing is bumped before tagging: a release
shows `0.7.0`, a working build shows `0.6.0-14-gbbdf755` and cannot be mistaken
for one.

## v0.6.0

_2026-08-23_

Five features, and a bug that had been hiding under a comment saying it was
fixed.

**More than one copy of a title.** Two paperbacks of one book are two objects,
each with its own condition, location and lending state. This meant breaking the
rule that an ISBN is unique, which every other feature here assumed, so it went
first: uniqueness now applies to single copies only, through a partial index.

**Collections.** Named parts of a shelf, one per book: physical from ebook, kept
from sold, yours from mine. Filing a book changes nothing about who may see it,
which is deliberate. A collection is shelving, not permission.

**Author pages, and merging.** Everybody your shelf credits, with their books
behind one click. When one person arrives spelled three ways you can fold them
together, and the merge writes nothing to any book: it records the decision, so
it is reversible, it survives a re-import that would otherwise split the name
again, and it can express a spelling no book carries.

**Quotes.** A passage worth keeping, with the page it is on and your own line
about it beside it. Kept separate from notes because one is meant to be verbatim
and the other is not.

**The book page folds.** Seventeen panels in one column became six collapsible
groups plus a heading that never folds. What arrives open depends on the book: a
loan section opens on a book that is out, copies on a book with more than one.
Your own choice to open or close a section wins over that, permanently, on that
device.

**The endless spinner is fixed, and it was two faults.** The client did not tell
the server it wanted JSON, so a portal answered an expired session with a
redirect rather than a 401; the service worker then served the cached shell to
the reload, so the reload never reached the portal. Round and round. Both are
closed, and a guard now makes a second reload in one page load impossible: a
loop degrades to a page that says what happened.

**Deep links survived nothing before this.** `/book/12` and every other client
route answered 404 on refresh, with a valid session, and had since v0.2.0. Five
documents said otherwise, one of them published. The shell is now served for an
unmatched path that is not an API route, that accepts HTML, and that is not an
asset, so a bookmark works, a refresh works, and a shared link works. `/login`
was 404ing too, which behind a portal is invisible and in the default local mode
is the sign-in form.

**Cache headers.** The shell revalidates, hashed assets do not. A reader holding
yesterday's page no longer asks for a script that a deploy deleted.

**Five migrations run on start**, in this order: `d1a7f36b9c58` adds lending
willingness, `b1e7c94a2d05` makes a second copy legal, `c2f95a80d417` creates
`collections`, `a9c4e7b21d03` creates `author_aliases`, and `d3f6b81c9a27`
creates `quotes`. All additive, all with a working downgrade, and none touches an
existing row's data. The copies one is the only one that changes a constraint:
it replaces the unique index on `books.isbn` with a partial one, so a downgrade
fails rather than silently dropping the second copy of anything.

**Dropped, so nobody goes looking.** Linking a physical book to an ebook: the
useful half of it already exists, since a copy can be marked as an ebook format
and two copies of one title are now two rows. MARC import and export, and
printable reports.

## v0.5.0

_2026-08-22_

Also in this release, after the section below was written:

**Covers are stored here rather than hotlinked.** A candidate is verified, then fetched
and written beside the book, so a cover no longer depends on a third party being
reachable from every reader's browser. `POST /api/books/covers/backfill` repairs a
library that predates this, a hundred books at a time, and reports what it could not
find. Fetching is restricted to an allowlist of hosts, which closed a server-side
request forgery that predates this release: a member-supplied `cover_url` was fetched
with redirects followed and no host check.

**The service worker no longer pins a broken cover for a month.** It cached
cross-origin covers `CacheFirst` with no restriction on what may be stored, and an
opaque response cannot be told from an error, so one failed fetch blanked a cover for
thirty days. Now `StaleWhileRevalidate`, only 200s are stored, and the cache is renamed
so already-poisoned entries are dropped rather than inherited.

**A fourth reading status, did not finish.** Started, not finished, not going back.
Recording progress on such a book returns it to reading; nothing deletes the log.

**The library can be read as a table**, nineteen columns, sortable on what the API can
actually order by, with the choice remembered. Cards gained a fold out.

**The health probe can fail.** It ran `SELECT 1`, which on an already-open SQLite handle
is served from cache and issues no RPC, so this app stayed ready for 39 hours through a
total storage outage. It now performs a filesystem operation with its own timeout, and
answers 503 when storage cannot be reached. Set `timeoutSeconds` above 2 on any probe
that calls it: the Kubernetes default of 1 makes the check inert.


Where you are in a book, and something that chases the books that are out.

**Two migrations run on start**, in this order: `f7c2a1e50b93` creates the
`reading_progress` table, and `a3e94c0d15f8` adds `loans.notified_at`. Both are
additive, both have a working downgrade, and neither touches an existing row's
data. The second drops and recreates the partial unique index on open loans
around its batch step, because batch mode rebuilds a SQLite table by reflecting
it and that index coming back as a plain unique one would forbid ever lending a
book twice.

### Added

**Reading progress.** Record the page you reached, or a percentage for an
audiobook or anything with no page count, as often as you like. It is an
append-only log rather than one editable number, which is what lets it answer
"how much did I read in March" as well as "where am I". Each entry can carry how
long the sitting was. The first entry on an unstarted book moves it to reading
and stamps the date, because saying where you are is the same claim the status
button makes; nothing ever moves a book to read on a page number, since page
counts come from catalogues and are off by one often enough that the last page
proves nothing.

A member's log is theirs. Two people reading the same copy see their own
positions and never each other's, on a shared shelf as much as a private book.

**Pages read, by month**, on the stats page. Computed from the differences
between consecutive positions, and covering page-tracked books only: an
audiobook records a percentage, and turning that into a page count would produce
a figure that adds up with the others while meaning something else.

**Overdue reminders, by webhook.** Endpaper can POST a digest of every overdue
loan to an address you choose, hourly, signed with HMAC-SHA256 so the receiver
can check it really came from here. How many days pass before the same loan is
chased again is yours to set. A generic webhook rather than email or one chat
service, because a self-hosted app should not carry an integration with
something only one household runs.

**Private books are never in it.** A webhook has no account behind it and lands
in a channel everyone reads, so a private title there would be readable by all
of them. The digest says how many it left out without naming one, and the owner
is still chased in the app, where the overdue view is per member. The settings
screen says this in words rather than leaving it to the documentation.

There is a **Send now** button beside the settings, which runs the digest
immediately and says what happened: sent, and to how many loans; or which of the
four reasons it sent nothing, because a switched-off toggle, a missing address, a
quiet week and a webhook that refused the request are four different problems and
only one of them is not a problem. That is what makes the feature checkable by a
person, and it is the endpoint to point an external cron at:
`ENABLE_OVERDUE_TICKER=false` turns the in-process timer off.

### Fixed

**A backup taken before this release still restores.** Adding a table to the
archive would have made every older backup fail with "the backup is missing:
reading_progress", because the restore required every table it knew about to be
present. A table added after format version 1 is now optional and restores as
empty, while a truncated archive missing `books` is refused as before.

**A restore now reports the reading statuses it put back.** `user_books` was
absent from the report, so a restore that dropped every member's entire reading
history read as a clean one. It is counted now, along with the progress log.

**Covers are downloaded and served from here, not linked to somebody else's
server.** A hotlinked cover needed five things to keep working: the image
service being up, the URL not rotting, this app being able to reach it, your
browser being able to reach it, and the content policy permitting it. Four of
those five are outside this application, so a shelf could go blank for a reason
nothing here could see or fix. Measured on the running deployment, the covers
directory held **zero** files, so that described every cover in the library. It
also stops your browser telling `covers.openlibrary.org` which books the
household owns, once per book, every time the grid draws.

Every way a book gets added now resolves a cover, including **the CSV import,
which never did**: a library that arrived that way showed the placeholder on
every single book and nothing in any log said why. The import itself does not
fetch, because a fetch per row over thousands of rows would hold the request
open until a proxy gave up on it. **Settings has a Covers section** that fetches
the ones that are missing, a hundred at a time, six at a time within that, and
tells you how many it stored, how many had a cover that could not be downloaded
from here, how many no service has one for, and how many are left. Each press
carries on from where the last one stopped, so a book that cannot be fixed does
not block the ones behind it, and reaching the end starts over. It is safe to
press twice. If a download fails the remote link is kept, so
the worst case is what the app did before.

**A cover URL nobody could parse used to break the repair button for everybody.** A URL
with an impossible port, like `:99999`, was accepted onto a book and then crashed every
attempt to fetch it, for every member, permanently, because one bad row is enough. It is
refused up front now, and a cover failure of any kind can no longer fail the request that
provoked it: adding a book always saves the book.

**Covers must come from one of the four image services this app knows about.**
`cover_url` can be typed by anybody with an account, and adding a book makes the
server fetch it, so without a host check that was an account holder choosing
which address this server connects to. Redirects are followed by hand, two hops
at most, and every hop is checked. The blind version of that predates covers
being stored at all.

**A fourth reading status: Did not finish.** Started, not going to be finished.
The date you started is kept, because that happened; the finish date is cleared,
so a book you gave up on is never counted in "books finished this year", and the
record of how far you got is left exactly where it is. Recording a new position
puts the book back to reading, because that is what picking it up again is.
Goodreads and StoryGraph shelves called `abandoned`, `dnf` or `did-not-finish`
all import onto it.

**Library cards fold out.** Title, author and up to three tags with the genre
first; press Details for the series, year, publisher, shelf, format, condition,
page count, the remaining tags and what the copy cost, without leaving the grid.

**A table view for the library**, toggled beside the sort control and remembered
in your browser. Nineteen columns of metadata, sortable on the ones the server
can order by, scrolling inside its own box so the page never slides sideways.

### Fixed, in the app

**Covers that had gone are back, and the cause was in your browser.** This is the fault
that was reported, and nothing on the server was wrong: the library had a cover URL on
every book, three of the four answered with a real image when fetched from the server, the
content policy allowed the host and DNS resolved it. The offline cache was storing cover
images with `CacheFirst` and no check on the response. A cross-origin image request cannot
tell a 404 from a picture, so a failed cover was cached as though it were one, and
`CacheFirst` then served it for **thirty days** without ever asking again. Covers are now
revalidated in the background, an error is never stored, and the cache has been renamed and
the poisoned one deleted, so the fix reaches browsers that already have the bad entries. It
also now covers all four image services rather than Open Library alone.

**The Goodreads lookup can be found.** It was a 14 pixel chain-link icon at 60%
opacity beside the title, with no label. It has moved down to the actions, with
its own words, at a contrast the rest of the app holds to.

**The health probe now detects the failure it was written to detect.** During a
total storage outage on 2026-08-22, `/api/healthz` answered 200 continuously and
the pod stayed ready for **39 hours**. `SELECT 1` on an already-open SQLite
handle is served from memory and never reaches the disk, so it could not fail in
the mode that mattered. It now also stats the data directory, which has to cross
the wire, under a timeout of its own so a hung mount is a failed check rather
than a handler that never answers.


## v0.4.0

Seven palettes, ten wallpapers, and a screen to choose them on.

**v0.3.0 was never released.** Its section below is a true record of what landed,
but no tag and no image were ever published for it, so there is nothing to
upgrade from. This release contains both, and upgrading from v0.2.1 goes
straight here.

**Two migrations run on start**, in this order: `c4d8e91a2f60` adds the three
appearance columns to `users`, and `e6f1a94b2d73` adds the flag that marks an
admin-created test account. Both are additive, both have a working downgrade,
and neither touches an existing row's data.

### Added

**Appearance is something you pick, at `/settings/appearance`.** A palette, light
or dark, and a wallpaper, applied the moment you choose and saved to your
account, so the look follows you from your laptop to your phone. Its own screen
rather than a row in the settings list, because the only honest preview of a
wallpaper is the page: the pattern is painted behind everything, so the picker is
the app with the controls laid over it. The preview on top of it is your own
first two books, not invented sample content.

**Seven palettes.** Endpaper, Catppuccin, Rose Pine, Gruvbox, Solarized,
Everforest and Nord, each in light and dark. The colours belong to their
projects; the lightness of each rung belongs to this app, so every palette clears
the same contrast floors rather than shipping whatever the upstream editor theme
happened to publish. Every correction, with the contrast that forced it, is
tabulated in `docs/theming.md`. Nord publishes no light theme, so its light
member is built here from Snow Storm and Polar Night, and the picker says so on
the tile rather than greying out a control every other palette leaves alone.

**Ten wallpapers, in two families.** Five after William Morris (Willow Bough,
Acanthus, Pimpernel, Strawberry Thief, Golden Lily) and five decorated papers
(Nonpareil, Seigaiha, Asanoha, Plait, Khatam). They are drawn rather than
shipped: every tile is generated in the browser from the palette's own ink, so a
pattern costs no download and follows whatever colours you chose. **None** and
**Surprise me** are tiles beside them, and a new account starts on Surprise me.

**Licences on the screen that offers them.** Six MIT notices and the note that
this project is not affiliated with Morris & Co.

**Test accounts an admin can switch into.** Sign in as any member from the
settings page to see the library as they see it, and come back the same way. The
query cache is dropped on every change of account, so nobody's private books
survive the switch.

**A top bar instead of a left rail**, and **lending to somebody who has no
account**: both landed before this release was tagged, and are described under
v0.3.0 below.

### Fixed

**The wallpaper no longer arrives a frame late.** The palette, the mode and the
pattern are applied together before React mounts, rather than the first two
synchronously and the third from an effect. Nobody noticed while the pattern was
faint and never changed; a picker makes it the first thing you watch for.

**Muted text on a light card was below AA.** `paper-400` and `paper-500` measure
2.35:1 and 3.83:1 against the card where WCAG wants 4.5, and were text in
fourteen places. A test now fails the build if either is used as light-mode text
again.

**One rose did both "want to read" and "delete".** They are separate colours now,
because a colour that means both a pleasure and a danger means neither.

**The green success message failed AA on every palette.** `text-green-600`
measured 2.79 to 3.22 against 4.5; it is `text-green-800` now, measured 6.19 to
7.13.

**Twenty-one controls drew their own focus ring**, at 2.24:1 against a page where
WCAG 1.4.11 wants 3:1, and sixteen of them killed the browser's own first. There
is one ring now, and a test that keeps it that way.

**More contrast was honoured on the default palette only.** The
`prefers-contrast: more` block was outranked by every palette block, so six of
the seven silently ignored it. It also turns the wallpaper off, and the picker
says why rather than showing an off state nobody chose.

### Changed

**Tag pills are no longer colour coded by category.** The category is written on
the pill, and the three hues cost fifteen tokens per mode to say the same thing
twice. A tag the household invented keeps the accent, which is the one
distinction with a reason.

## v0.3.0

Four bug reports, and what fixing them turned up underneath.

### Fixed

**No cover appeared on a German shelf.** Every stored cover was blocked by the
browser, with a 200 on the record and nothing in any log. `covers.py` resolves a
978-3 ISBN through the DNB's cover service, and that host was never added to the
Content-Security-Policy, which was a hand-written list beside it. The policy is
now derived from the one list of hosts, and a test walks the AST of every backend
module to keep cover URLs from being written anywhere else: `metadata.py` held six
of them, which is the door the same bug would have come back through.

**Google Books thumbnails could not render either.** Google serves them over plain
http, which is mixed content on an https page and blocked whatever the policy
says. They are upgraded on the way in, on every path that stores a cover, and a
one-shot migration upgrades the rows already stored.

**A cover that failed to load took the layout with it.** The old handler removed
the image from the flow, which collapsed the book page's header to nothing and
dropped the back button on top of the title. Every cover in the app now falls back
to the same placeholder, at the same size.

**The back button did nothing on a deep link.** It was `navigate(-1)`, and a
shared link, a reload or a PWA cold start has no prior entry to go back to. It now
goes back where there is somewhere to go, and to the library where there is not.

**Registration refused the attempt and charged you for it.** Under `ldap` and
`proxy` auth the rate limiter ran before the refusal, so an anonymous caller could
exhaust a real budget on a route that can never succeed. The refusal also told
proxy deployments their accounts were "managed by the directory", where there need
not be one.

**A backup restored covers the browser blocks.** A restore inserts through Core,
so the column validator never fired. It calls the upgrade itself now.

### Added

**Lend to somebody who has no account.** A neighbour, a colleague, a book club.
The borrower is either a member or a typed name, exactly one of the two, enforced
by a CHECK constraint rather than by the schema alone, because a restore and an
import do not go through the schema.

**A top bar instead of a left rail.** Library, scan and loans stay on the bar as
icons; everything else moved into a menu behind the account trigger, which still
names the person signed in. The rail spent 56px of a phone's width on every screen
and had nowhere to open a menu into. Under proxy auth the menu no longer offers
sign out or switch account: the upstream owns the session and both were inert.

**A network failure says so.** A rejected request used to print the browser's own
"Failed to fetch", untranslated, to whoever was standing in a tunnel.

### Security

A cover URL is now required to be `https://` or one of our own uploads. Nothing
was exploitable through the values this rejects, and all of them become
exploitable the day `img-src` gains a wildcard or a cover is rendered outside an
image tag.

### Tested

The login and registration flow through the HTTP routes and the UI in all three
auth modes, which had thorough unit tests for the backends and nothing for the
routes.

## v0.2.1

Documentation only. No code change, and the image is a rebuild of the same
source.

The README's feature list had fallen behind what v0.2.0 actually shipped. It
omitted **per-book privacy**, **series gap detection** and **duplicate merge**,
which are three of the things this project does that most alternatives do not,
and said nothing about rapid scanning, ratings and notes, due dates and overdue
loans, bulk edits, saved views, statistics or the health endpoint. It also still
said the first account to *register* becomes admin, which stopped being the
whole story once proxy and LDAP deployments got an admin bootstrap.

Rewritten and grouped, and it now links the changelog.

## v0.2.0

The first release that publishes both source and an image. v0.1.0 got half way:
GitHub received the source, Docker Hub received nothing.

### Added

**Metadata, four sources instead of two.** The DNB and K10plus are asked
concurrently and their answers merged, then Open Library, then Google Books.
Which is asked first is decided by the ISBN prefix, so a 978-3 goes to the DNB.
No key is required for any of the first three, and Google is optional.

**Covers are verified before they are stored.** A candidate URL is fetched and
answered three ways: present, definitely absent, or unknown. Unknown keeps the
URL, so a momentary 5xx at the image host does not throw away a cover that
exists.

**Import from anything, not just Goodreads.** Columns are guessed rather than
required, with a preview before anything is written. Measured against real
exports from Goodreads, StoryGraph, LibraryThing and Calibre, and a list
somebody typed by hand.

**Backup and restore.** The whole library plus every cover as one zip.

**Tags a household can invent for itself**, beside a curated vocabulary grown
from 32 to 105 and grouped by category in the picker.

**Trash.** Deleting a book is reversible, with a window to change your mind.

Also: saved searches, a wishlist view, overdue loans that say so, and format,
condition, price, purchase date and purchase source on a book.

### Fixed

**Proxy and LDAP deployments had no admin bootstrap.** Registration is 403 in
both modes and admin came only from a configured group, so deploying with
`AUTH_MODE=proxy` and no groups header produced a library nobody could
administer, and switching an existing local deployment to a directory demoted
the existing admin on their first page load.

**The cover cookie was a copy of the access token.** It is now scoped and
refused everywhere but the cover route, so a copy that escapes cannot be
replayed against the API. `POST /auth/logout` clears it; nothing did before, so
it outlived the session.

**A restore could hand a live session to the wrong person.** It replaces the
users table, so the id in an existing token may afterwards belong to somebody
else. Tokens now carry an epoch that a restore rerolls.

**Foreign keys were not enforced**, which made every `ON DELETE CASCADE` in the
schema decorative. Turned on, along with WAL and a busy timeout, and every
foreign key column is now indexed.

**One open loan per book is a database constraint.** Merging two records used to
leave both open, so a book could be out with two people at once.

**Uploads are refused before they reach the disk.** A 200 MB request aimed at
the 5 MB cover endpoint was spooled to a temporary file in full and only then
answered with a 413.

**A failed cover upload no longer destroys the cover that was there.**

**Rate limits** on library import and on the metadata fan-out, which reaches as
many as four public catalogues per call.

**Re-scanning a book you already own** offers to open it, rather than answering
with a sentence and no way forward.

**The account menu was unreadable on a phone**, folded into a 56px rail.

### Changed

- POST /api/books/bulk/ownership is removed. `POST /api/books/bulk` with
  `set_ownership` has the same body, the same permission rules and the same
  result.
- `GET /api/healthz` is the health endpoint. Container probes should point at
  it rather than `/`, which is answered from disk and stays healthy when the
  database is not.

## v0.1.0

Source published to GitHub. The image did not publish.
