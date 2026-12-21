/**
 * English messages. This file is the source of truth for the key set.
 *
 * `de.ts` is typed against it, so a key added here without a German
 * translation is a compile error rather than an English string appearing
 * mid-sentence in a German page.
 *
 * House style for these strings: no em dashes. They do not survive
 * translation cleanly, they are hard to type on the phone keyboards this app
 * is mostly used from, and German typography uses them differently. Commas,
 * full stops and parentheses instead.
 */

export const en = {
  // ── Navigation and shell ────────────────────────────────────────────────
  "nav.library": "Library",
  "nav.scan": "Scan",
  "nav.loans": "Loans",
  "nav.stats": "Stats",
  "nav.settings": "Settings",
  "nav.patrons": "Patrons",
  "nav.desk": "Desk",
  "nav.deskWaiting": "{count} waiting",
  "nav.libraryStats": "Library Statistics",
  "nav.menu": "Menu",
  // The trigger names the signed-in member, so the top bar says who you are
  // without opening anything.
  "nav.menuFor": "Menu for {name}",
  "nav.switchAccount": "Switch Account",
  "nav.exportLibrary": "Export Library",
  // What each export button writes, shown on hover. The button itself reads
  // the format's name, which is what a person saving the file looks for.
  "nav.exportFormat.csv": "A spreadsheet with every column",
  "nav.exportFormat.txt": "Plain text, one book after another",
  "nav.exportFormat.html": "A web page that opens without a connection",
  "nav.exportFormat.marcxml": "MARC records for another library's system",
  "nav.logout": "Logout",
  // Not "Logout". Under proxy auth nothing here signs anybody out: it drops
  // the test account session, and the upstream names the admin again.
  "nav.returnToMyAccount": "Return to my account",

  // ── Common ──────────────────────────────────────────────────────────────
  "common.cancel": "Cancel",
  "common.save": "Save",
  "common.saving": "Saving...",
  "common.edit": "Edit",
  "common.delete": "Delete",
  "common.done": "Done",
  "common.add": "Add",
  "common.close": "Close",
  "common.undo": "Undo",
  "common.back": "Back",
  "common.tryAgain": "Try again",
  "common.loading": "Loading...",
  "common.somethingWentWrong": "Something went wrong.",
  "common.cannotReachServer":
    "The server could not be reached. Check your connection and try again.",
  "common.selectAll": "Select all",
  "common.clearSelection": "Clear selection",
  "common.selectedCount": "{count} selected",

  // ── Reading status ──────────────────────────────────────────────────────
  "status.unread": "Unread",
  "status.want_to_read": "Want to Read",
  "status.reading": "Reading",
  "status.read": "Read",
  // Named for what Openreads and BookLogr both call it, rather than
  // "Abandoned": a third spelling of the same shelf costs a reader a moment
  // every time, and matching the two apps that ship it costs nothing.
  "status.did_not_finish": "Did not finish",
  "status.all": "All",
  "status.mine": "My Reading Status",

  // ── Ownership ───────────────────────────────────────────────────────────
  "ownership.owned": "On the shelf",
  "ownership.not_owned": "Not owned",
  "ownership.unknown": "Not confirmed",
  "ownership.withdrawn": "Withdrawn",
  "ownership.lost": "Lost",
  "ownership.licensed": "Licensed ebook",
  "ownership.label": "Ownership",
  "ownership.filterAll": "Any",
  "ownership.explain":
    "Whether a copy is physically here. Separate from whether you have read it.",
  "copyLoss.isLost":
    "This copy is lost. Found puts it back on the shelf; a loan declared lost stays lost.",
  "copyLoss.markLost": "Mark lost",
  "copyLoss.markLostExplain":
    "For a copy missing from the shelf with no loan. A copy on loan is lost by declaring its loan lost.",
  "copyLoss.found": "Found",
  "copyLoss.foundTitle": "Found this copy?",
  "copyLoss.foundExplain":
    "The copy goes back on the shelf. A replacement charge still owed on it is cancelled, and one already paid becomes a refund due. Marking it lost again charges nobody.",
  "copyLoss.refused.copyOnLoan":
    "This copy is on loan: declare its loan lost instead.",
  "copyLoss.refused.notOnTheShelf":
    "Only a copy on the shelf can be marked lost.",
  "copyLoss.refused.notLost": "This copy is not lost.",
  "copyLoss.failed": "Could not change the copy.",
  "ownership.confirmSelected": "Mark as on the shelf",
  "ownership.markNotOwned": "Mark as not owned",
  "ownership.bulkResult":
    "{updated} updated, {unchanged} already set, {skipped} skipped.",
  "ownership.unconfirmedBanner":
    "{count} books have not been confirmed as being on your shelf.",
  "ownership.reviewThem": "Review them",

  // The in app overdue reminder and the broken channel notice, both on the
  // library page because it is the screen somebody passes without going
  // looking. Neither has a plural form: this catalogue interpolates and does
  // not inflect, so every phrase has to read for one and for several.
  "library.overdueBanner": "{count} loans need chasing.",
  "library.overdueBannerAction": "See them",
  "library.channelBroken": "Messages are not getting through on {channels}.",
  "library.channelBrokenAction": "Check the settings",
  "library.vocabularyOffer":
    "No subject vocabulary is copied here yet, so every subject lookup asks its source. A copy can be downloaded in the settings, under Subject vocabularies.",
  "library.vocabularyOfferAction": "Open the settings",
  "library.vocabularyOfferDismiss": "Dismiss",
  "library.vocabularyLoading":
    "A subject vocabulary is being copied here. Its progress is shown in the settings, under Subject vocabularies.",
  "library.vocabularyLoadingAction": "Show the progress",

  // ── Library ─────────────────────────────────────────────────────────────
  "library.title": "Library",
  "library.scanButton": "+ Scan",
  "library.search": "Search books...",
  "library.searchLabel": "Search books",
  "library.sortLabel": "Sort books",
  "library.tags": "Tags",
  "library.clear": "Clear",
  "library.loadMore": "Load more",
  "library.noBooks": "No books found",
  "library.adjustFilters": "Try adjusting your filters",
  "library.scanFirstBook": "Scan a barcode to add your first book",
  "library.couldNotLoad": "Could not load your library.",
  "library.select": "Select",
  "library.viewLabel": "How the library is shown",
  "library.viewGrid": "Covers",
  "library.viewTable": "Table",
  "library.viewList": "List",
  "library.loaned": "Loaned",
  "library.originLabel": "Where the books came from",
  "library.originAll": "Harvested or added",
  "library.originHarvested": "Harvested",
  "library.originAdded": "Added here",
  "library.harvestRun": "Harvest run",

  "sort.title_asc": "Title A to Z",
  "sort.title_desc": "Title Z to A",
  "sort.author": "Author",
  "sort.year_desc": "Year (newest)",
  "sort.year_asc": "Year (oldest)",
  "sort.newest": "Recently added",
  "sort.series": "Series order",
  "sort.ddc": "Dewey number",
  "classification.section": "Classification",
  "classification.filter": "Classification",
  "classification.headings": "Subjects and numbers",
  "classification.divisions": "Dewey shelf",
  "classification.noneOnBook": "No classification yet.",
  "classification.noneToFilter": "Nothing in the library carries one yet.",
  "classification.filterBy": "Show only books carrying {heading}",
  "classification.scheme.ddc": "Dewey",
  "classification.scheme.lcc": "Library of Congress",
  "classification.scheme.gnd": "GND",
  "classification.scheme.lcsh": "Subject heading",
  "classification.kind.content": "Content type",
  "classification.kind.carrier": "Carrier type",
  "pendingHeadings.section": "Suggested by a harvest",
  "pendingHeadings.explain":
    "A harvested record suggests these. None is on the book until it is confirmed.",
  // A whole phrase for one, as `public.resultCountOne`: no plural engine here.
  "pendingHeadings.confirm": "Confirm all {count}",
  "pendingHeadings.confirmOne": "Confirm",
  "pendingHeadings.discard": "Discard",
  "pendingHeadings.discardConfirm":
    "Discard these suggestions? A later harvest of the same record will not suggest them again.",
  "pendingHeadings.discardConfirmOne":
    "Discard this suggestion? A later harvest of the same record will not suggest it again.",
  "headingField.section": "Add a heading",
  "headingField.label": "Find a heading",
  "headingField.placeholder": "Type the start of a heading",
  "headingField.vocabulary": "Vocabulary",
  "headingField.settingTitle": "Heading field",
  "headingField.setting": "Offer headings from the local vocabularies",
  "headingField.settingHint":
    "On a book, a heading field offers headings from a loaded copy of a vocabulary as you type. It reads only the copy on this server.",
  "purchaseSuggestions.settingTitle": "Purchase suggestions",
  "purchaseSuggestions.setting": "Take purchase suggestions from patrons",
  "purchaseSuggestions.settingHint":
    "A signed in patron can suggest a title for the library to buy from their account at home. Staff accept, order or decline each on the Maintenance page, and the patron sees where it stands.",
  "onlineLinks.section": "Online links",
  "onlineLinks.relation.resource": "The resource itself",
  "onlineLinks.relation.version": "A version of it",
  "onlineLinks.remove": "Remove {link}",
  "onlineLinks.removeConfirm":
    "Remove the link {link}? Importing the record again puts it back.",
  "onlineLinks.relation.related": "Related",
  "openAccess.section": "Free online copy",
  "openAccess.ask": "Look for a free online copy",
  "openAccess.asking": "Looking…",
  "openAccess.askHint":
    "Sends this book's ISBN to Crossref, and its DOI to Unpaywall. Nothing is kept until it is chosen below.",
  "openAccess.noDoi": "Crossref registers no DOI for this book.",
  "openAccess.doi": "DOI found: {doi}",
  "openAccess.doiKept": "DOI {doi}, already on this book.",
  "openAccess.notAsked":
    "Unpaywall was not asked: an admin has not set a contact address for it in Settings.",
  "openAccess.noCopy": "Unpaywall knows of no free copy.",
  "openAccess.linkKept": "already a link on this book",
  "openAccess.keepDoi": "Keep the DOI",
  "openAccess.keepLink": "Keep the link",
  "openAccess.keepBoth": "Keep both",
  "openAccess.failed": "The free copy lookup failed.",

  // ── Book detail ─────────────────────────────────────────────────────────
  "book.uploadCover": "Upload Cover",
  "book.refreshMetadata": "Refresh Metadata",
  "book.libraryLink": "Find it at my library",
  "book.refreshing": "Refreshing...",
  "book.by": "by {author}",
  "book.isbn": "ISBN: {isbn}",
  "book.pages": "{count} pages",
  "book.privateToggle": "Private (only visible to me)",
  "book.privateBadge": "Private",
  "book.approvalCopyStaysPublic":
    "A copy lent with an admin's approval stays public. An admin can file it elsewhere first.",
  "book.description": "Description",
  "book.contentsNote": "Contents",
  "book.categories": "Categories",
  "book.notFound": "Book not found.",
  "book.remove": "Move to Trash",
  "book.movedToTrash": "Moved to the trash.",
  "book.refused.onLoanTrash":
    "This copy is out on loan, so it was not moved to the trash. Return it first.",
  // The way round is named, not only the refusal: a private copy may still
  // change its own fields, and a public copy may change the description.
  "book.descriptionShared":
    "This copy is private, but its description (the title, the author and the other details) is shared with a copy somebody else can see, so it cannot be changed from here. Change it from a public copy, where there is one, or change only this copy's own fields.",
  "book.noTags": "No tags yet",
  "book.addTag": "+ Add",
  "book.removeTag": "Remove {tag}",

  // ── What a store calls a book ─────────────────────────────────────────────
  //
  // Whole phrases carrying the value, because these sit in the same row as
  // `book.isbn` and have to read the way it does rather than as a bare code.
  //
  // "Reference" rather than the scheme's own acronym, and the word is borrowed
  // rather than invented: `enrich.field.google_books_id` already spells a
  // Google volume id that way. "ASIN" names nothing to somebody who has not
  // met Amazon's catalogue, while the store's name and what the number is for
  // between them say the whole of it. `classification.scheme.lcsh` makes the
  // same trade for the same reason.
  //
  // `identifier.other` is for a scheme this catalogue has no name for. The
  // generated enum is a snapshot of a committed schema, so a scheme the server
  // knows and this build does not is reachable, and a chip that said nothing
  // would hide the value it is there to show.
  "identifier.asin": "Amazon reference: {value}",
  "identifier.google_books": "Google Books reference: {value}",
  "identifier.calibre_uuid": "Calibre reference: {value}",
  "identifier.doi": "DOI: {value}",
  "identifier.other": "{scheme} reference: {value}",
  // The chip's own sentence goes in the placeholder, and what that buys is a
  // control a reader can place: "Remove B00J4YQKHY" says nothing about which
  // of the page's controls it is or which store the number came from, where
  // "Remove Amazon reference: B00J4YQKHY" says both. **It is not what tells
  // two chips apart**, which is worth saying because it reads as though it
  // were: a book carrying two ASINs is what merging two Kindle entries
  // produces, and those two are separated by the value in either spelling. So
  // what the bare value costs is the naming, not the distinguishing.
  "identifier.remove": "Remove {identifier}",
  // **Scoped to this page, because that is the largest claim this string can
  // carry and be true.** A tag goes back on from the picker beside it, so
  // removing one asks nothing; nothing here adds an identifier, which is the
  // fact a member needs before pressing.
  //
  // **Three wordings, and the two that failed both described the world rather
  // than the page.** "Nothing can put it back" was false: a merge moves the
  // row. "Only importing again and merging brings it back" was false the
  // other way, and worse, because a member presses on a promise: where the
  // book already holds the ISBN its store file carries, the re-import is a
  // 409 and there is no second book to merge.
  // `models.BookIdentifier` carries when that road is open. A confirm has no
  // room for a condition, so it makes no claim about roads at all.
  "identifier.removeConfirm":
    "Remove {value}? Nothing on this page puts it back.",

  // ── Book detail sections ────────────────────────────────────────────────
  // Names for the collapsible groups. Two rules held while naming them.
  //
  // Each is deliberately different from every heading and control inside it: a
  // handle and the panel it opens must not answer to the same name, which is
  // why this is not "On the shelf" or "Lending", both of which are already
  // buttons in the sections that would have carried them. A test counts each
  // name and requires exactly one button to answer to it.
  //
  // Four of the six name an errand rather than a category of data, because a
  // handle is read by somebody looking for something to do. The other two do
  // not, and are named here rather than left as silent exceptions: "Notes and
  // quotes" and "About this book" are read for what is in them, and no verb
  // describes either better than its nouns do.
  "section.reading": "Your reading",
  "section.filing": "Filing this copy",
  "section.copies": "Your copies",
  "section.lending": "Lending this copy",
  "section.writing": "Notes and quotes",
  "section.about": "About this book",

  // ── Field names ─────────────────────────────────────────────────────────
  //
  // Shared by the card's fold out and the table view. Whole phrases, because
  // a table column header read on its own has no sentence around it.
  "field.title": "Title",
  "field.author": "Author",
  "field.publisher": "Publisher",
  "field.year": "Year published",
  "field.language": "Language",
  "field.pageCount": "Page count",
  "field.readingStatus": "Reading status",
  "field.rating": "Rating",
  "field.ownership": "Ownership",
  "field.addedBy": "Added by",
  "field.addedAt": "Date added",
  // The cataloguer's two, offered in library mode only.
  //
  // "Call number" rather than "Shelf mark", because it is what the notation is
  // called in Dewey and in Library of Congress alike, and because "shelf" is
  // already taken here: `location.label` is the prose about where a book
  // actually stands in this house.
  "field.callNumber": "Call number",
  "field.classification": "Subjects",

  // ── Choosing the table's columns ────────────────────────────────────────
  "columns.label": "Columns",
  "columns.summary": "{shown} of {total}",
  "columns.reset": "Back to the usual columns",
  "columns.alwaysShown": "The title is always shown.",

  // ── The card's fold out ─────────────────────────────────────────────────
  "card.details": "Details",
  "card.detailsFor": "Details for {title}",

  // ── Enrichment ──────────────────────────────────────────────────────────
  "enrich.button": "Find more details",
  "enrich.working": "Searching...",
  "enrich.updated": "Added: {fields}.",
  "enrich.nothingNew":
    "Nothing new found. The details here are already complete.",
  "enrich.pickTitle": "Which edition is this?",
  "enrich.pickHint":
    "Pick the printing you are holding. Only empty fields are filled in, so nothing you typed is replaced.",
  "enrich.proposedClassifications": "Proposed classifications",
  "enrich.noClassifications": "No classifications proposed.",
  "enrich.notFound": "Google Books does not have a record for this book.",
  "enrich.disabled":
    "Google Books lookup is switched off. An admin can enable it in Settings.",
  "enrich.field.subtitle": "subtitle",
  "enrich.field.author": "author",
  "enrich.field.publisher": "publisher",
  "enrich.field.year": "year",
  "enrich.field.description": "description",
  "enrich.field.contents_note": "contents note",
  "enrich.field.page_count": "page count",
  "enrich.field.language": "language",
  "enrich.field.categories": "categories",
  "enrich.field.cover_url": "cover",
  "enrich.field.google_books_id": "reference",

  // ── Goodreads ───────────────────────────────────────────────────────────
  "goodreads.lookup": "Look up on Goodreads",

  // ── Scan ────────────────────────────────────────────────────────────────
  "scan.title": "Scan Barcode",
  "scan.pointAtBarcode": "Point at barcode",
  "scan.torch": "Camera light",
  "scan.holdFurtherBack":
    "Nothing yet? Hold the book further back so the camera can focus.",
  "scan.startScanning": "Start scanning",
  "scan.stopScanning": "Stop scanning",
  "scan.cameraIdle": "The camera is off",
  "scan.cameraIdleHint":
    "Nothing is recorded and the camera stays closed until you start it.",
  "scan.notABook":
    "Read {code}, which is not a book barcode. Look for the one above the ISBN.",
  "scan.printed.open": "Barcode will not scan? Read the printed number",
  "scan.printed.close": "Scan the barcode instead",
  "scan.printed.aim":
    "Fill the box with the ISBN line, or the digits under the barcode",
  "scan.printed.loading": "Loading the text reader...",
  "scan.printed.read": "Read the number",
  "scan.printed.reading": "Reading...",
  "scan.printed.confirm":
    "Check this against the number printed on the book before looking it up.",
  "scan.printed.found": "Read ISBN {isbn}",
  "scan.printed.lookUp": "Look it up",
  "scan.printed.misread":
    "Read {code}, but its check digit does not match, so a digit was misread. Hold the book still, closer to the light, and read again.",
  "scan.printed.nothing":
    "No ISBN in the box. Line the number up inside it and read again.",
  "scan.printed.again": "Read again",
  "scan.printed.unavailable":
    "The text reader could not start in this browser. Type the ISBN below instead.",
  "scan.tryAgain": "Try again",
  "scan.cameraUnavailable": "Camera unavailable",
  "scan.cameraUnloaded":
    "The scanner did not load. Reloading the page brings it back; a typed ISBN still works.",
  "scan.orEnterManually": "Or enter ISBN manually:",
  "scan.isbnLabel": "ISBN",
  "scan.lookUp": "Look up",
  "scan.lookingUp": "Looking up book...",
  "scan.invalidIsbn":
    "That does not look like a valid ISBN. Check the digits and try again.",
  "scan.notFoundManual":
    "No details found for ISBN {isbn}. You can still add it by hand.",
  "scan.unansweredManual":
    "No catalogue answered for ISBN {isbn}. You can still add it by hand.",
  "scan.addByHand": "Add it by hand",
  "scan.titleRequired": "Title *",
  "scan.titlePlaceholder": "Book title",
  "scan.authorField": "Author",
  "scan.authorPlaceholder": "Author name",
  "scan.couldNotAdd": "Could not add the book.",
  "scan.openTheOneWeHave": "Open the copy already in the library",
  // The add door's refusal for an ISBN only the trash holds, one holder not
  // being the caller's own. Said on the single scan and on a rapid queue row.
  "scan.inTrash":
    "In the trash and not added by you, so it was not added. Put it back, or ask the member who added it, or an admin if nobody did, to delete it for good, and add it again.",
  // The warning the confirm card shows before the save. The two strengths are
  // worded apart on purpose: only the ISBN match is the same edition.
  "scan.alreadyHeldIsbn": "This book is already in the library: same ISBN.",
  "scan.alreadyHeldTitleAuthor":
    "Possibly the same book: one in the library has this title and author.",
  "scan.addCover": "Add cover photo (optional)",
  "scan.replaceCover": "Replace cover photo (optional)",
  "scan.privateBook": "Private (only visible to me)",
  "scan.addToLibrary": "Add to Library",
  "scan.adding": "Adding...",
  "scan.tagsSelected": "({count} selected)",

  // ── Search (Google Books, before a book exists) ─────────────────────────
  "search.orSearchByTitle": "Or search by title:",
  "search.placeholder": "Title, author, or both",
  "search.label": "Search by title or author",
  "search.button": "Search",
  "search.searching": "Searching...",
  "search.noResults": "No matches. Try fewer words, or add the book by hand.",
  "search.pickHint":
    "Pick one to fill in the details. Nothing is saved until you confirm.",
  "search.withoutKey":
    "Searching Open Library. A Google Books key adds descriptions and genres.",
  // The catalogues are named rather than counted. "Search harder" on its own
  // describes the machine's effort and says nothing about what the extra wait
  // buys, and a reader deciding whether to spend it wants to know which
  // catalogue is being offered.
  "search.slow.offer": "{names} are slower than a quick search waits for.",
  "search.slow.button": "Search harder",
  "search.slow.done": "Every catalogue was asked.",
  // The refused state. One long search runs at a time, so a second reader
  // asking at the same moment gets an ordinary search and would otherwise press
  // the button, wait, and see the identical offer come back with no reason.
  //
  // **Ours, not theirs, and the first draft said theirs.** It read "The slow
  // catalogues were busy with another search", which blames the third parties
  // for a limit that is entirely this application's: `_HARDER_AT_ONCE` refused
  // the slot and those catalogues were never asked at all. A security critic
  // caught it as the claim-nobody-checked shape this whole feature exists to
  // remove, one notch milder and in our own copy.
  "search.slow.busy":
    "Only one long search runs at a time. Try again in a moment.",
  // Not "no matches": nothing was asked. Saying so is the same rule as the 409
  // this replaced, which exists because reporting a fact the app never checked
  // sends somebody off to type a book in by hand.
  "search.slow.nothingAsked":
    "Nothing was searched. Every catalogue this library has switched on is a slow one.",
  // Library mode only: which catalogues produced a candidate, by the names the
  // settings list shows. A merged row names every catalogue that answered.
  "search.source.from": "Source: {names}",
  // Library mode only: a cataloguer narrows one lookup or one search to some of
  // the catalogues this library asks. Never stored, so the hint says so.
  "search.narrow.title": "Ask only some catalogues",
  "search.narrow.chosen": "Asking only {names}",
  "search.narrow.lookupHint":
    "For the next ISBN scanned or typed. Nothing ticked asks every catalogue.",
  "search.narrow.searchHint":
    "For the next search only. Nothing ticked asks every catalogue.",
  "search.narrow.asked": "Asked only {names}.",
  "search.narrow.refused":
    "The catalogues this library asks have changed, so nothing was asked. The choices offered are now up to date.",

  // ── Loans ───────────────────────────────────────────────────────────────
  "loans.title": "Loans",
  "loans.showAll": "Show all",
  "loans.activeOnly": "Active only",
  "loans.none": "No loans",
  "loans.noneActive": "No active loans",
  "loans.allAccountedFor": "All books are accounted for",
  "loans.loanedToBy": "Loaned to {to} by {by}",
  // Whole phrases, not "Loaned to" plus a name: German does not keep the
  // English word order, and the borrower here is a name rather than a member.
  "loans.loanedToExternalBy": "Loaned to {name} (no account) by {by}",
  "loans.returnedOn": "Returned {date}",
  // A loan declared lost closes at the instant it is declared (ticket 844), so
  // its card says lost where a returned one says returned, never both.
  "loans.lostOn": "Lost {date}",
  "loans.lost": "Lost",
  "loans.claimedOn": "Claimed returned {date}",
  "loans.declareLost": "Declare lost",
  "loans.claimReturned": "Claims returned",
  "loans.withdrawClaim": "Withdraw the claim",
  "loans.declareLostTitle": "Declare this loan lost?",
  "loans.declareLostExplain":
    "The loan closes as lost and the copy leaves the shelf until it is found. A patron's loan is charged as the library's fees set.",
  "loans.claimTitle": "The borrower says it came back?",
  "loans.claimExplain":
    "The loan stays open and still counts toward the borrower's loans, but it is no longer chased and its late days stop today. A return, a declare lost or withdrawing the claim ends it.",
  "loans.refused.notOut": "This loan is closed already, or its copy changed.",
  "loans.refused.claimed": "This loan is claimed returned already.",
  "loans.refused.notClaimed": "This loan carries no claim.",
  "loans.refused.feesNotInForce":
    "Only a patron's loan is charged, and only while fees are on.",
  "loans.replacement": "Replacement in {currency}",
  "loans.replacementFromPrice": "From the copy's purchase price.",
  "loans.replacementFromDefault": "The library's default replacement.",
  "loans.replacementNone":
    "Nothing is charged on its own: the copy has no price in this currency and the library sets no default, or the patron pays no fees. Type an amount to charge one.",
  "loans.replacementTyped": "Charged as typed.",
  "loans.replacementCleared": "No replacement is charged.",
  "loans.processingBeside": "Beside it, a processing fee of {amount}.",
  "loans.replacementUnread":
    "What the declare charges could not be read; it charges the computed amount.",
  "loans.lossFailed": "Could not change the loan.",
  "loans.lentPastLimit": "Lent past the loan limit by {by}",
  "loans.markReturned": "Mark Returned",
  "loans.updating": "Updating...",
  "loans.management": "Loan Management",
  "loans.loanTo": "Loan to...",
  "loans.loanToLabel": "Loan to",
  "loans.loanButton": "Loan",
  "loans.askForApproval": "Ask an admin",
  "loans.markAsReturned": "Mark as Returned",
  "loans.badge": "Loaned to {name}",
  "loans.badgeExternal": "Loaned to {name}, who has no account",
  "loans.borrowerMember": "A member",
  "loans.borrowerExternal": "Someone else",
  "loans.borrowerKind": "Who is borrowing it",
  "loans.externalNameLabel": "Borrower's name",
  "loans.externalNamePlaceholder": "Who has it",
  "loans.couldNotLoad": "Could not load the loans.",
  "loanRequests.title": "Waiting for approval",
  "loanRequests.couldNotLoad": "Could not load the requests.",
  "loanRequests.pending": "Waiting for an admin to approve.",
  "loanRequests.approved": "Approved and lent.",
  "loanRequests.beingFetched": "Approved, being fetched.",
  "loanRequests.readyForPickup": "Approved and ready for pickup at the desk.",
  "loanRequests.pickupCancelled": "Approved, then the pickup was cancelled.",
  "loanRequests.pickupLapsed": "Approved, and not collected in time.",
  "loanRequests.pickupNotFound":
    "Approved, but the copy was not found on the shelf.",
  "loanRequests.declined": "Declined by an admin.",
  "loanRequests.cancelled": "Withdrawn.",
  "loanRequests.askedBy": "Asked by {name}",
  "loanRequests.for": "For {name}",
  "loanRequests.forPatron": "For a registered patron",
  "loanRequests.closed": "This request has already been answered or withdrawn.",
  "loanRequests.copyTaken":
    "This copy is out or put aside for another pickup, so it cannot be approved now.",
  "loanRequests.heldForAnother":
    "This copy is put aside for another reader, so it cannot be approved now.",
  "loanRequests.approveNotForLoan":
    "This copy is marked not for loan. Approve again to put it aside all the same.",
  "loanRequests.approve": "Approve",
  "loanRequests.decline": "Decline",
  "loanRequests.cancel": "Withdraw the request",

  // ── Notes ───────────────────────────────────────────────────────────────
  "notes.title": "Notes",
  "notes.none": "No notes yet",
  "notes.placeholder": "Add a note...",
  "notes.addLabel": "Add a note",
  "notes.editLabel": "Edit note",
  // The two halves of the same fact, said in the two places a member asks it.
  // The badge borrows `book.privateToggle`'s words on purpose: one phrase for
  // privacy across the app, so a member who has read it on a book does not
  // have to work out whether a note means something else by it.
  //
  // The hint says "added here" rather than naming the note as private or not,
  // because it is about a note that does not exist yet. That is also why it is
  // the half that cannot be dropped: it is the only one of the two that a
  // member reads before writing, and a badge cannot un-publish a note somebody
  // typed believing it was private.
  "notes.privateBadge": "Only visible to me",
  "notes.sharedHint":
    "Notes added here are visible to every member who can see this book.",

  // ── Custom fields ───────────────────────────────────────────────────────
  // A fact the household keeps that the schema does not know about. The first
  // one, and the reason the feature exists, is a link to the same book in a
  // calibre-web instance.
  "customFields.title": "Custom fields",
  "customFields.explain":
    "Facts this library keeps about a book that Endpaper has no place for, like a link to the same book in another app.",
  "customFields.none": "No custom fields yet",
  "customFields.nameLabel": "Field name",
  "customFields.namePlaceholder": "Calibre-web",
  "customFields.kindLabel": "What it holds",
  "customFields.kindText": "Text",
  "customFields.kindUrl": "A web link",
  "customFields.addButton": "Add field",
  "customFields.renameLabel": "New name for {name}",
  // Named rather than "This will remove 12 values". A count of the books
  // carrying a field would have to be counted across books the reader may not
  // see, so the sentence says every book instead of a number that would be
  // wrong in the reader's favour.
  "customFields.deleteConfirm":
    "Delete {name}? Its value is removed from every book, and this cannot be undone.",
  "customFields.bookNone": "Nothing filled in yet",
  "customFields.editButton": "Edit details",
  "customFields.valuePlaceholder": "Leave empty to clear",
  // The link opens away from this app, so it says so before it is pressed.
  "customFields.opensElsewhere": "Opens in a new tab",
  "patronFields.title": "Patron details",
  "patronFields.explain":
    "Details the library keeps on every patron record beyond the ones Endpaper has a box for. Each is one line of text, filled in on the patron form.",
  "patronFields.none": "No patron details defined yet",
  "patronFields.nameLabel": "Detail name",
  "patronFields.namePlaceholder": "School class",
  "patronFields.addButton": "Add detail",
  "patronFields.renameLabel": "New name for {name}",
  "patronFields.deleteConfirm":
    "Delete {name}? Its value is removed from every patron record, and this cannot be undone.",
  "patronFields.refused.nameTaken": "Another detail already has this name.",
  "patronFields.refused.full":
    "No more details can be defined. Delete one to add another.",

  // ── Classification schemes ──────────────────────────────────────────────
  // The four built in schemes and a library's own. A rule is how a scheme's
  // numbers sort on a shelf, chosen once because every stored key used it.
  "schemes.title": "Classification schemes",
  "schemes.explain":
    "The schemes a book's classification may come from. Add your own to catalogue under a scheme Endpaper does not know; how its numbers sort is chosen once.",
  "schemes.codeLabel": "Code",
  "schemes.nameLabel": "Name",
  "schemes.ruleLabel": "Sorts like",
  "schemes.ruleGeneric": "Plain text",
  "schemes.ruleDewey": "Dewey",
  "schemes.ruleLcc": "Library of Congress",
  "schemes.addButton": "Add scheme",
  "schemes.renameLabel": "New name for {name}",
  "schemes.deleteConfirm": "Delete {name}? This cannot be undone.",
  // The count is of the books the reader can see, and says so: another
  // member's private book blocks the delete too and is not counted. A whole
  // phrase for one, as `public.resultCountOne`: no plural engine here.
  "schemes.inUse":
    "{count} books you can see still use this scheme, so it cannot be deleted.",
  "schemes.inUseOne":
    "1 book you can see still uses this scheme, so it cannot be deleted.",
  "schemes.inUseUnseen":
    "Books you cannot see still use this scheme, so it cannot be deleted.",

  // ── Subject vocabularies ────────────────────────────────────────────────
  // GND subjects and LCSH, each kept as a local copy where its licence allows.
  // A lookup never waits on a copy: until one loads it asks the source live.
  "vocabularies.title": "Subject vocabularies",
  "vocabularies.explain":
    "A local copy of a vocabulary answers subject lookups without asking its source each time. Until a copy is downloaded, and while it downloads, lookups ask the source live.",
  "vocabularies.download": "Download",
  "vocabularies.refresh": "Refresh",
  "vocabularies.licence": "Licence: {licence}",
  "vocabularies.licenceNone": "No licence declared",
  "vocabularies.notCopyable":
    "Its licence does not permit a local copy, so lookups always ask the source live.",
  "vocabularies.notLoaded": "Not downloaded yet. Lookups ask the source live.",
  "vocabularies.fetched": "Fetched {date}, {count} entries.",
  "vocabularies.released": "Released by the source {date}.",
  "vocabularies.releasedUnknown": "The source gave no release date.",
  "vocabularies.phaseQueued": "Waiting to start",
  "vocabularies.phaseFetching": "Downloading",
  "vocabularies.phaseConverting": "Converting",
  "vocabularies.phaseLoading": "Loading",
  "vocabularies.phaseFailed": "The last download failed.",
  "vocabularies.phasePercent": "{phase}: {percent}%",
  "vocabularies.failedBecause": "The last download failed: {error}",

  // ── Quotes ──────────────────────────────────────────────────────────────
  "quotes.title": "Quotes",
  "quotes.none": "No quotes yet",
  "quotes.placeholder": "Copy out a passage...",
  "quotes.addLabel": "The passage",
  "quotes.editLabel": "Edit quote",
  "quotes.addButton": "Add quote",
  // Every field on this page needs a name of its own. The book page already
  // has a "Page" number field (reading progress) and an "Add" button (notes),
  // and two controls with one accessible name is a screen reader reading the
  // same label twice with no way to tell which is which.
  "quotes.pageLabel": "Page the quote is on",
  "quotes.editPageLabel": "Edit the page the quote is on",
  "quotes.pagePlaceholder": "Page",
  "quotes.noteLabel": "What you want to say about it",
  "quotes.editNoteLabel": "Edit what you said about it",
  "quotes.notePlaceholder": "Why this one (optional)",
  "quotes.onPage": "p. {page}",
  "quotes.empty": "No quotes saved yet",
  "quotes.emptyHint": "Open a book and copy out a passage worth keeping.",
  "quotes.couldNotLoad": "Could not load the quotes.",
  "quotes.pagination": "Quote pages",
  "quotes.pageOf": "Page {page} of {of}",
  "quotes.previous": "Previous",
  "quotes.next": "Next",

  // ── Stats ───────────────────────────────────────────────────────────────
  "stats.title": "Collection Stats",
  "stats.booksInLibrary": "books in your library",
  "stats.byMember": "Books Added by Member",
  "stats.byType": "By Type",
  "stats.byGenre": "By Genre",
  "stats.byAge": "By Age",
  "stats.byCustomTag": "By Your Tags",
  "stats.byCollection": "By Collection",
  "stats.finishedByMonth": "Finished, by Month",
  "stats.finishedTotal": "books finished",
  "stats.pagesByMonth": "Pages Read, by Month (books tracked by page)",

  "stats.averageRating": "average of {count} ratings",
  "stats.overTime": "Books Added Over Time",
  "stats.couldNotLoad": "Could not load your stats.",
  "stats.loading": "Loading stats",
  // The library statistics page, library mode only. A partial figure is one
  // whose period reaches past the loan retention window.
  "libraryStats.title": "Library Statistics",
  "libraryStats.cashUpLink": "Cash up a day",
  "cashUp.title": "Cash up",
  "cashUp.back": "Back to the statistics",
  "cashUp.day": "Day",
  "cashUp.print": "Print",
  "cashUp.loading": "Loading the cash up",
  "cashUp.couldNotLoad": "Could not load the cash up.",
  "cashUp.noCurrency": "No currency is chosen, so no fee is taken.",
  "cashUp.taken": "Receipts taken",
  "cashUp.voided": "Receipts voided",
  "cashUp.totals": "Totals by till",
  "cashUp.none": "None.",
  "cashUp.receipt": "No.",
  "cashUp.time": "Taken",
  "cashUp.method": "Paid by",
  "cashUp.till": "Till",
  "cashUp.total": "Total",
  "cashUp.voidedAt": "Voided",
  "cashUp.takenTotal": "Taken",
  "cashUp.voidedTotal": "Voided",
  "cashUp.net": "Net",
  "cashUp.refunded": "Refunds given",
  "cashUp.refundsVoided": "Refunds voided",
  "cashUp.refundedTotal": "Refunded",
  "cashUp.givenAt": "Given",
  "cashUp.givenAs": "Given as",
  "cashUp.till.desk": "Desk",
  "cashUp.till.station": "Station",
  // The yearly return (A9): the DBS and ISO 2789 sheets, and how the stock is sorted.
  "libraryStats.yearlyReturnLink": "Yearly return",
  "yearlyReturn.title": "Yearly return {year}",
  "yearlyReturn.back": "Back to the statistics",
  "yearlyReturn.year": "Year",
  "yearlyReturn.print": "Print",
  "yearlyReturn.download": "Download CSV",
  "yearlyReturn.loading": "Loading the return",
  "yearlyReturn.couldNotLoad": "Could not load the return.",
  "yearlyReturn.refused": "The value was not saved.",
  "yearlyReturn.edition":
    "The German library statistics on the DBS form of {edition}, and the ISO 2789 core sheet.",
  "yearlyReturn.draft": "The year has not ended, so this is a draft.",
  "yearlyReturn.position": "No.",
  "yearlyReturn.line": "Line",
  "yearlyReturn.value": "Value",
  "yearlyReturn.unit": "Unit",
  "yearlyReturn.mark": "Source",
  "yearlyReturn.entry": "Type in",
  "yearlyReturn.enterFor": "Value for {line}",
  "yearlyReturn.clearFor": "Remove the value typed for {line}",
  "yearlyReturn.save": "Save",
  "yearlyReturn.clear": "Remove",
  "yearlyReturn.repeats": "Repeats the DBS line",
  "yearlyReturn.computedWas": "computed {value}",
  "yearlyReturn.partial": "partial",
  "yearlyReturn.unmarked.title":
    "Lines 24 and 25 are partial: nobody has said whether these collections hold children's and youth books. Mark each below before filing.",
  "yearlyReturn.unmarked.deleted":
    "A collection deleted since, which can no longer be marked: type lines 24 and 25 in",
  "yearlyReturn.yes": "Yes",
  "yearlyReturn.no": "No",
  "yearlyReturn.csv.sheet": "Sheet",
  "yearlyReturn.sheet.dbs": "German library statistics (DBS)",
  "yearlyReturn.sheet.iso": "ISO 2789 core sheet",
  "yearlyReturn.section.I": "General",
  "yearlyReturn.section.II": "Users and visits",
  "yearlyReturn.section.III": "Media and their use",
  "yearlyReturn.section.IV": "Spending and funding",
  "yearlyReturn.section.V": "Staff",
  "yearlyReturn.section.VI": "Services",
  "yearlyReturn.mark.computed": "Computed",
  "yearlyReturn.mark.entered": "Typed in",
  "yearlyReturn.mark.notAvailable": "Not available",
  "yearlyReturn.why.byHand": "To type in",
  "yearlyReturn.why.noYearEnd": "No stock was taken at the end of December",
  "yearlyReturn.why.notCounted": "Not counted yet, to type in",
  "yearlyReturn.unit.count": "Count",
  "yearlyReturn.unit.hours": "Hours",
  "yearlyReturn.unit.money": "Money",
  "yearlyReturn.unit.squareMetres": "Square metres",
  "yearlyReturn.unit.fte": "Full time equivalents",
  "yearlyReturn.unit.yesNo": "Yes or no",
  "yearlyReturn.mappings.title": "How the stock is sorted",
  "yearlyReturn.mappings.hint":
    "Say for each collection whether it holds children's and youth books; copies on a location marked closed stacks count as stack stock, apart from the open shelves.",
  "yearlyReturn.mappings.loading": "Loading the sorting",
  "yearlyReturn.mappings.couldNotLoad": "Could not load the sorting.",
  "yearlyReturn.mappings.refused": "The change was not saved.",
  "yearlyReturn.mappings.collections": "Children's and youth books",
  "yearlyReturn.mappings.places": "Closed stacks",
  "yearlyReturn.mappings.noCollections": "No collection yet.",
  "yearlyReturn.mappings.unmarked": "Not marked yet",
  "yearlyReturn.mappings.children": "Children's and youth books",
  "yearlyReturn.mappings.notChildren": "Not children's books",
  "yearlyReturn.mappings.noPlaces": "No copy has a location yet.",
  "yearlyReturn.mappings.place": "{place}, {copies} copies",
  "yearlyReturn.line.population": "Population of the library's town",
  "yearlyReturn.line.libraries": "Libraries",
  "yearlyReturn.line.branches": "of which branches",
  "yearlyReturn.line.mobile": "of which mobile libraries",
  "yearlyReturn.line.service_points": "External service points",
  "yearlyReturn.line.floor_area": "Public floor area",
  "yearlyReturn.line.main_floor_area": "of which in the main library",
  "yearlyReturn.line.yearly_hours": "Opening hours in the year, staffed",
  "yearlyReturn.line.yearly_hours_open_library":
    "Opening hours in the year, open library",
  "yearlyReturn.line.click_and_collect": "Click and collect or delivery",
  "yearlyReturn.line.weekly_hours": "Weekly hours of the main library, staffed",
  "yearlyReturn.line.weekly_hours_open_library":
    "Weekly hours of the main library, open library",
  "yearlyReturn.line.visits": "Visits",
  "yearlyReturn.line.stock": "Physical media",
  "yearlyReturn.line.loans": "Loans",
  "yearlyReturn.line.physical_loans": "Loans of physical media",
  "yearlyReturn.line.open_access": "Stock on open shelves",
  "yearlyReturn.line.open_access_loans": "Loans from open shelves and e media",
  "yearlyReturn.line.closed_stacks": "Stock in closed stacks",
  "yearlyReturn.line.print": "Print media on open shelves",
  "yearlyReturn.line.print_loans": "Loans of print media",
  "yearlyReturn.line.children": "of which children's and youth books",
  "yearlyReturn.line.children_loans":
    "of which loans of children's and youth books",
  "yearlyReturn.line.non_print": "Non print media on open shelves",
  "yearlyReturn.line.non_print_loans": "Loans of non print media",
  "yearlyReturn.line.e_media": "E media of the library",
  "yearlyReturn.line.e_media_consortium": "E media of the consortium",
  "yearlyReturn.line.e_loans": "E media loans",
  "yearlyReturn.line.additions": "Additions, without e media",
  "yearlyReturn.line.donations": "of which donated",
  "yearlyReturn.line.platforms": "Licensed platforms, services and databases",
  "yearlyReturn.line.virtual_use": "Use of virtual offers",
  "yearlyReturn.line.print_subscriptions": "Print subscriptions",
  "yearlyReturn.line.electronic_subscriptions": "Electronic subscriptions",
  "yearlyReturn.line.exchange_stock": "Exchange or block stock used",
  "yearlyReturn.line.interlibrary_received": "Interlibrary loans received",
  "yearlyReturn.line.interlibrary_given": "Interlibrary loans given",
  "yearlyReturn.line.running_costs": "Spending",
  "yearlyReturn.line.acquisitions": "Acquisitions",
  "yearlyReturn.line.virtual_acquisitions":
    "of which licences for virtual media",
  "yearlyReturn.line.staff_costs": "Staff costs",
  "yearlyReturn.line.other_costs": "Other running costs",
  "yearlyReturn.line.investment": "One off investment",
  "yearlyReturn.line.total_costs": "Total spending",
  "yearlyReturn.line.own_funds": "Spending of the library's own body",
  "yearlyReturn.line.third_party_funds": "Third party funds",
  "yearlyReturn.line.funding_eu": "Third party funds: European Union",
  "yearlyReturn.line.funding_federal": "Third party funds: federal",
  "yearlyReturn.line.funding_state": "Third party funds: state",
  "yearlyReturn.line.funding_district": "Third party funds: district",
  "yearlyReturn.line.funding_church": "Third party funds: diocese or church",
  "yearlyReturn.line.funding_other": "Third party funds: other",
  "yearlyReturn.line.own_income": "Own income",
  "yearlyReturn.line.fee_income": "Fee income, toward own income",
  "yearlyReturn.line.annual_fee": "Annual fee",
  "yearlyReturn.line.posts": "Posts on the establishment plan",
  "yearlyReturn.line.employed": "People employed",
  "yearlyReturn.line.staff_fte": "Staff capacity",
  "yearlyReturn.line.librarians": "Librarians",
  "yearlyReturn.line.library_assistants": "Library assistants",
  "yearlyReturn.line.funded_staff": "Staff from funding programmes",
  "yearlyReturn.line.other_staff": "Other staff",
  "yearlyReturn.line.volunteers": "Volunteers",
  "yearlyReturn.line.volunteer_fte": "Volunteer capacity",
  "yearlyReturn.line.trainees": "Trainees",
  "yearlyReturn.line.training_hours": "Training hours of the staff",
  "yearlyReturn.line.workplaces": "User workplaces",
  "yearlyReturn.line.computer_workplaces": "of which computer workplaces",
  "yearlyReturn.line.internet_terminals": "of which public internet terminals",
  "yearlyReturn.line.homepage": "Library website",
  "yearlyReturn.line.web_catalogue": "Web catalogue",
  "yearlyReturn.line.interactive_services": "Interactive functions",
  "yearlyReturn.line.social_web": "Social web",
  "yearlyReturn.line.email_enquiries": "Enquiries by email",
  "yearlyReturn.line.virtual_stock": "Virtual stock",
  "yearlyReturn.line.information_services": "Active information services",
  "yearlyReturn.line.wifi": "Wireless network",
  "yearlyReturn.line.social_work": "Social library work",
  "yearlyReturn.line.partners": "Partners",
  "yearlyReturn.line.written_partnerships": "of which agreed in writing",
  "yearlyReturn.line.events": "Tours, events and exhibitions",
  "yearlyReturn.line.online_events": "of which online",
  "yearlyReturn.line.introductions": "Introductions to the library",
  "yearlyReturn.line.children_events": "Events for children and young people",
  "yearlyReturn.line.adult_events": "Events for adults",
  "yearlyReturn.line.exhibitions": "Exhibitions",
  "yearlyReturn.line.other_events": "Other events",
  "yearlyReturn.line.event_attendance": "Visits to events",
  "yearlyReturn.line.online_attendance": "of which online",
  "yearlyReturn.line.school_libraries": "School libraries looked after",
  "yearlyReturn.line.administration_libraries":
    "Administration libraries looked after",
  "yearlyReturn.line.contracted_services": "Other contracted services",
  "yearlyReturn.line.rfid": "RFID issue and return",
  "yearlyReturn.line.mobile_devices": "Mobile devices",
  "yearlyReturn.line.friends": "Friends of the library",
  "yearlyReturn.line.iso_loans": "Initial loans",
  "yearlyReturn.line.iso_renewals": "Renewals",
  "yearlyReturn.line.iso_active_users": "Active users",
  "yearlyReturn.line.iso_visits": "Visits",
  "yearlyReturn.line.iso_in_house_use": "In house use",
  "yearlyReturn.line.iso_additions": "Additions",
  "yearlyReturn.line.iso_withdrawals": "Withdrawals",
  "yearlyReturn.line.iso_stock": "Collection",
  "libraryStats.loading": "Loading the statistics",
  "libraryStats.couldNotLoad": "Could not load the statistics.",
  "libraryStats.chooseDays": "Choose a first and a last day.",
  "libraryStats.periodLabel": "Period",
  "libraryStats.period.day": "Day",
  "libraryStats.period.week": "Week",
  "libraryStats.period.month": "Month",
  "libraryStats.period.quarter": "Quarter",
  "libraryStats.period.year": "Year",
  "libraryStats.period.custom": "Custom",
  "libraryStats.comparisonLabel": "Compared with",
  "libraryStats.comparison.previous": "the period before",
  "libraryStats.comparison.lastYear": "the same period last year",
  "libraryStats.comparison.none": "nothing",
  "libraryStats.to": "to",
  "libraryStats.from": "From",
  "libraryStats.until": "Until",
  "libraryStats.earlier": "Earlier",
  "libraryStats.later": "Later",
  "libraryStats.change": "{change} against the comparison",
  "libraryStats.changePoints":
    "{change} percentage points against the comparison",
  "libraryStats.partial":
    "May be short: loans older than the retention period are no longer kept.",
  "libraryStats.nothingWhole":
    "Nothing to show for this period: members see whole months only, and loans older than the retention period are no longer kept.",
  "libraryStats.metric.copiesHeld": "Copies held",
  "libraryStats.metric.titlesHeld": "Titles held",
  "libraryStats.metric.issues": "Loans issued",
  "libraryStats.metric.overdueNow": "Overdue now",
  "libraryStats.metric.validCards": "Valid library cards",
  "libraryStats.metric.processingBacklog": "Copies waiting to be processed",
  "libraryStats.part.late1to7": "Up to 7 days late",
  "libraryStats.part.late8to30": "8 to 30 days late",
  "libraryStats.part.late31to90": "31 to 90 days late",
  "libraryStats.part.lateOver90": "Over 90 days late",
  "libraryStats.part.unnumbered": "No number",
  "libraryStats.part.unlabelled": "No spine label",
  "libraryStats.part.unclassified": "No classification",
  "libraryStats.part.unshelved": "No shelf location",
  "libraryStats.part.isbn": "No ISBN",
  "libraryStats.part.author": "No author",
  "libraryStats.part.year": "No year",
  "libraryStats.part.language": "No language",
  "libraryStats.part.cover": "No cover",
  "libraryStats.part.subject": "No subject",
  "libraryStats.part.description": "No description",
  "libraryStats.part.hand": "Made by hand",
  "libraryStats.part.import": "Imported",
  "libraryStats.part.harvest": "Harvested",
  "libraryStats.part.typedCatalogue": "A catalogue added here",
  "libraryStats.part.catalogue": "A catalogue",
  "libraryStats.part.unknown": "Unknown",
  "libraryStats.part.titles": "Titles",
  "libraryStats.part.authors": "Authors",
  "libraryStats.part.unidentifiedAuthors": "Authors without an identifier",
  "libraryStats.part.existingOnly": "An existing number only",
  "libraryStats.part.nearDuplicates": "Spelled like another",
  "libraryStats.part.locations": "Locations",
  "libraryStats.part.expected": "Expected",
  "libraryStats.part.sightings": "Sightings",
  "libraryStats.part.station": "Stations",
  "libraryStats.part.visitor": "Visitor devices",
  "libraryStats.part.expiring": "Expiring soon",
  "libraryStats.part.pending": "Waiting to join",
  "libraryStats.part.revoked": "Revoked",
  "libraryStats.part.printedSpine": "Spine labels printed",
  "libraryStats.part.printedItem": "Item labels printed",
  "libraryStats.part.withoutSpine": "No spine label",
  "libraryStats.part.withoutItem": "No item label",
  "libraryStats.part.database": "Database",
  "libraryStats.part.covers": "Covers",
  "libraryStats.part.oldestReturned": "Oldest loan kept",
  "libraryStats.metric.missingFields": "Titles missing a field",
  "libraryStats.metric.recordOrigin": "Where the records came from",
  "libraryStats.metric.editedHere": "Records edited here",
  "libraryStats.metric.authorityWork": "Headings to confirm",
  "libraryStats.metric.duplicates": "Groups of possible duplicates",
  "libraryStats.metric.copyIdentity": "Copies without an accession number",
  "libraryStats.metric.classificationCoverage": "Titles classified",
  "libraryStats.metric.locationHygiene": "Shelf locations",
  "libraryStats.metric.catalogueRecords": "Records kept from a catalogue",
  "libraryStats.metric.stocktakes": "Stocktakes closed",
  "libraryStats.metric.missingAtStocktake": "Missing at stocktake",
  "libraryStats.metric.misplaced": "Misplaced copies",
  "libraryStats.metric.foundBySearch": "Ticked by search",
  "libraryStats.metric.unknownCodes": "Unknown codes read",
  "libraryStats.metric.notCheckedLately": "Locations not checked in a year",
  "libraryStats.metric.devices": "Devices joined",
  "libraryStats.metric.labels": "Labels printed",
  "libraryStats.metric.storage": "Storage used",
  "libraryStats.metric.retention": "Loans due for deletion",
  "libraryStats.metric.copiesPerTitle": "Titles by copies held",
  "libraryStats.metric.stockByFormat": "Copies by format",
  "libraryStats.metric.stockAge": "Age of the stock",
  "libraryStats.metric.condition": "Copies by condition",
  "libraryStats.metric.notForLoan": "Copies not freely lent",
  "libraryStats.metric.ownershipStates": "Copies by ownership",
  "libraryStats.metric.turnover": "Turnover",
  "libraryStats.metric.loansPerCopy": "Copies by loans in the period",
  "libraryStats.metric.neverLent": "Copies never lent",
  "libraryStats.metric.deadStock": "Copies not lent in two years",
  "libraryStats.metric.onLoan": "Copies on loan now",
  "libraryStats.metric.renewals": "Renewals",
  "libraryStats.metric.loansWithRenewals": "Loans and renewals",
  "libraryStats.metric.returns": "Returns",
  "libraryStats.metric.lateReturns": "Late returns",
  "libraryStats.metric.loanTime": "Mean loan time",
  "libraryStats.metric.renewalsRefused": "Renewals refused",
  "libraryStats.metric.activeBorrowers": "Active borrowers",
  "libraryStats.metric.newRegistrations": "New registrations",
  "libraryStats.metric.cardsLapsed": "Cards lapsed",
  "libraryStats.metric.erasures": "Patrons erased",
  "libraryStats.metric.cardsByCategory": "Valid cards by category",
  "libraryStats.metric.catchment": "Valid cards by postcode area",
  "libraryStats.metric.selfService": "Valid cards with an account",
  "libraryStats.metric.reachable": "Valid cards with an email address",
  "libraryStats.metric.feeExempt": "Valid cards exempt from fees",
  "libraryStats.metric.approvalRequests": "Approval requests filed",
  "libraryStats.metric.pickupsFiled": "Copies put aside",
  "libraryStats.metric.pickupOutcomes": "Pickups closed",
  "libraryStats.metric.pickupTimes": "Mean time to the counter",
  "libraryStats.metric.putBack": "Copies to put back",
  "libraryStats.metric.holds": "Holds placed",
  "libraryStats.metric.holdQueues": "Holds waiting",
  "libraryStats.metric.requestLimitHits": "Requests refused at the limit",
  "libraryStats.metric.demandPressure": "Holds waiting per copy",
  "libraryStats.metric.buySignals": "Titles worth another copy",
  "libraryStats.metric.feesCharged": "Fees charged",
  "libraryStats.metric.feesSettled": "Fees settled",
  "libraryStats.metric.feesOutstanding": "Fees owed",
  "libraryStats.metric.feesAccruing": "Fees running on open loans",
  "libraryStats.metric.feeCollectionRate":
    "Collected against charged this period",
  "libraryStats.hidden": "hidden",
  "libraryStats.part.oneCopy": "One copy",
  "libraryStats.part.twoCopies": "Two copies",
  "libraryStats.part.threeOrFourCopies": "3 or 4 copies",
  "libraryStats.part.fiveOrMoreCopies": "5 or more copies",
  "libraryStats.part.noLoan": "Not lent",
  "libraryStats.part.oneLoan": "Once",
  "libraryStats.part.twoToFourLoans": "2 to 4 times",
  "libraryStats.part.fiveToNineLoans": "5 to 9 times",
  "libraryStats.part.tenOrMoreLoans": "10 times or more",
  "libraryStats.part.published0to4": "Published in the last 5 years",
  "libraryStats.part.published5to9": "Published 5 to 9 years ago",
  "libraryStats.part.published10to19": "Published 10 to 19 years ago",
  "libraryStats.part.published20plus": "Published 20 or more years ago",
  "libraryStats.part.publishedUnknown": "Year of publication unknown",
  "libraryStats.part.addedUnder1": "Added within a year",
  "libraryStats.part.added1to4": "Added 1 to 4 years ago",
  "libraryStats.part.added5to9": "Added 5 to 9 years ago",
  "libraryStats.part.added10plus": "Added 10 or more years ago",
  "libraryStats.part.neverLent": "Never lent",
  "libraryStats.part.inUse": "In use by its owner",
  "libraryStats.part.reserved": "On a shelf not for loan",
  "libraryStats.part.restricted": "On a shelf for admins only",
  "libraryStats.part.approval": "Lent with approval",
  "libraryStats.part.issues": "Loans",
  "libraryStats.part.copies": "Copies",
  "libraryStats.part.idle12": "Not lent in a year",
  "libraryStats.part.idle24": "Not lent in two years",
  "libraryStats.part.idle36": "Not lent in three years",
  "libraryStats.part.lendable": "Copies that may be lent",
  "libraryStats.part.renewals": "Renewals",
  "libraryStats.part.returned": "Returned",
  "libraryStats.part.renewalsExhausted": "No renewals left",
  "libraryStats.part.renewedJustNow": "Renewed a moment before",
  "libraryStats.part.tooSoon": "Too early to renew",
  "libraryStats.part.wanted": "Somebody waiting",
  "libraryStats.part.noLoanPeriod": "No loan period",
  "libraryStats.part.readingRoom": "Reading room loan",
  "libraryStats.part.claimedReturned": "Claimed returned",
  "libraryStats.part.noFormat": "No format recorded",
  "libraryStats.part.noCategory": "In no category",
  "libraryStats.part.noPostcode": "No postcode recorded",
  "libraryStats.part.hiddenGroups": "Other groups",
  "libraryStats.part.withAccount": "With an account",
  "libraryStats.part.withoutAccount": "Without an account",
  "libraryStats.part.withEmail": "With an email address",
  "libraryStats.part.withoutEmail": "Without an email address",
  "libraryStats.part.exempt": "Exempt from fees",
  "libraryStats.part.liable": "Paying fees",
  "libraryStats.part.renewed": "Cards renewed",
  "libraryStats.part.approved": "Approved",
  "libraryStats.part.declined": "Declined",
  "libraryStats.part.cancelled": "Withdrawn",
  "libraryStats.part.decisionMinutes": "Mean wait for a decision",
  "libraryStats.part.doorDesk": "At the desk",
  "libraryStats.part.doorPatron": "Asked by the patron",
  "libraryStats.part.doorLectern": "At the Lectern",
  "libraryStats.part.doorApproval": "Approved request",
  "libraryStats.part.doorAutomatic": "Renewed by itself",
  "libraryStats.part.doorHold": "Filling a hold",
  "libraryStats.metric.loansByDoor": "Loans by door",
  "libraryStats.metric.loadByDoor": "Desk load by door",
  "libraryStats.metric.stationTransactions":
    "Loans, returns and renewals per station",
  "libraryStats.metric.readingRoomLoans": "Reading room loans",
  "libraryStats.metric.usesHere": "Uses in the building",
  "libraryStats.metric.useWithInHouse": "Use including in the building",
  "libraryStats.part.usedHere": "Uses in the building",
  "libraryStats.part.doorStation": "At a station",
  "libraryStats.part.doorBookPage": "On the copy's page",
  "libraryStats.part.doorSelfService": "Self service",
  "libraryStats.part.doorStocktake": "Found at a stocktake",
  "libraryStats.part.removedStation": "A removed station",
  "libraryStats.part.collected": "Collected",
  "libraryStats.part.pickupCancelled": "Cancelled",
  "libraryStats.part.lapsed": "Not collected in time",
  "libraryStats.part.notFound": "Not found on the shelf",
  "libraryStats.part.ready": "Put on the counter",
  "libraryStats.part.collectMinutes": "Mean time on the counter",
  "libraryStats.part.collectedFromCounter": "Collected from the counter",
  "libraryStats.part.toFetch": "To fetch",
  "libraryStats.part.onTheCounter": "On the counter",
  "libraryStats.part.filled": "Filled",
  "libraryStats.part.expired": "Expired",
  "libraryStats.part.waitDays": "Mean wait until filled",
  "libraryStats.part.longest": "Longest queue",
  "libraryStats.part.waiting": "Holds waiting",
  "libraryStats.part.feeOverdue": "Overdue",
  "libraryStats.part.feeManual": "Charged by hand",
  "libraryStats.part.feeCard": "Card fee",
  "libraryStats.part.feeReplacement": "Replacement of a lost copy",
  "libraryStats.part.feeProcessing": "Processing of a lost copy",
  "libraryStats.part.voided": "Voided",
  "libraryStats.part.refunded": "Refunded",
  "libraryStats.part.waived": "Waived",
  "libraryStats.part.writtenOff": "Written off",
  "libraryStats.part.owed30": "Up to 30 days old",
  "libraryStats.part.owed90": "31 to 90 days old",
  "libraryStats.part.owed365": "91 to 365 days old",
  "libraryStats.part.owedOver365": "Over a year old",
  "libraryStats.collections.title": "Use by collection",
  "libraryStats.collections.none": "No copy is held.",
  "libraryStats.collections.collection": "Collection",
  "libraryStats.collections.unfiled": "Filed in no collection",
  "libraryStats.collections.copies": "Copies",
  "libraryStats.collections.issues": "Loans",
  "libraryStats.collections.turnover": "Turnover",
  "libraryStats.collections.relativeUse": "Relative use",
  "libraryStats.collections.idle": "Not lent in {months} months",
  "libraryStats.mostLent.title": "Lent most in the period",
  "libraryStats.mostLent.none": "Nothing was lent in the period.",
  "libraryStats.mostLent.book": "Title",
  "libraryStats.mostLent.loans": "Loans",
  "libraryStats.saturation.title": "Files with every place taken",
  "libraryStats.saturation.none": "No file lends a limited number at once.",
  "libraryStats.saturation.firstOf": "The {shown} fullest of {total} files.",
  "libraryStats.saturation.book": "Title",
  "libraryStats.saturation.copies": "Places",
  "libraryStats.saturation.fullDays": "Days full",
  "libraryStats.saturation.share": "Share of days",
  "libraryStats.queues.title": "Titles with a queue now",
  "libraryStats.queues.none": "Nobody waits for a title.",
  "libraryStats.queues.firstOf": "The {shown} longest of {total} queues.",
  "libraryStats.queues.book": "Title",
  "libraryStats.queues.waiting": "Waiting",
  "libraryStats.queues.copies": "Copies",
  "libraryStats.queues.buy": "Buy signal",
  "libraryStats.queues.buyYes": "{ratio} or more per copy",
  "libraryStats.weeding.title": "Weeding list",
  "libraryStats.weeding.horizon": "Not lent in",
  "libraryStats.weeding.months": "{count} months",
  "libraryStats.weeding.none": "Every copy was lent within that time.",
  "libraryStats.weeding.shown": "{shown} of {total} copies shown",
  "libraryStats.weeding.download": "Download CSV",
  "libraryStats.weeding.fileName": "weeding-list",
  "libraryStats.weeding.book": "Title",
  "libraryStats.weeding.accession": "Accession number",
  "libraryStats.weeding.location": "Location",
  "libraryStats.weeding.collection": "Collection",
  "libraryStats.weeding.added": "Added",
  "libraryStats.weeding.lastLent": "Last lent",
  "libraryStats.weeding.never": "Never",
  "libraryStats.weeding.loans": "Loans in all",
  "libraryStats.weeding.condition": "Condition",
  "libraryStats.partialStocktake":
    "May be short: a stocktake was closed before this was counted.",
  "libraryStats.partialOpeningHours":
    "May be short: printer downtime counts only while the library's opening hours and time zone are set.",
  "libraryStats.tabsLabel": "Statistics",
  "libraryStats.tab.overview": "Overview",
  "libraryStats.tab.collection": "Collection",
  "libraryStats.tab.circulation": "Circulation",
  "libraryStats.tab.patrons": "Patrons",
  "libraryStats.tab.requests": "Requests",
  "libraryStats.tab.money": "Money",
  "libraryStats.tab.catalogue": "Catalogue",
  "libraryStats.tab.stocktake": "Losses and stocktake",
  "libraryStats.tab.digital": "Digital lending",
  "libraryStats.tab.devices": "Devices",
  "libraryStats.tab.system": "System",
  "libraryStats.system.title": "Installation",
  "libraryStats.system.release": "Release",
  "libraryStats.system.schema": "Database schema",
  "libraryStats.system.archived": "Last backup built",
  "libraryStats.system.archiveSize": "Size of the last backup",
  "libraryStats.system.restored": "Last restore",
  "libraryStats.system.never": "Never",
  "libraryStats.tab.hours": "Hours and visits",
  "libraryStats.metric.scheduledHours": "Hours scheduled open",
  "libraryStats.metric.visits": "Visits",
  "libraryStats.metric.loansPerOpenHour": "Loans per open hour",
  "libraryStats.metric.virtualVisits": "Visits to the online catalogue",
  "libraryStats.metric.catalogueSearches": "Catalogue searches",
  "libraryStats.metric.emptySearches": "Searches that found nothing",
  "libraryStats.metric.availabilityAsks": "Availability asked",
  "libraryStats.metric.protocolUse": "SRU and OAI requests",
  "libraryStats.metric.lookups": "ISBN lookups",
  "libraryStats.part.doorCounter": "Door counter",
  "libraryStats.part.typedIn": "Typed in",
  "libraryStats.part.openDays": "Days open",
  "libraryStats.part.closedDays": "Days closed",
  "libraryStats.part.loansAndRenewals": "Loans and renewals",
  "libraryStats.part.hoursOpen": "Hours open",
  "libraryStats.metric.lost": "Copies lost",
  "libraryStats.metric.claims": "Claimed returned",
  "libraryStats.metric.foundAgain": "Lost copies found again",
  "libraryStats.metric.replacementRecovered":
    "Replacement charges recovered this period",
  "libraryStats.part.lossDeclared": "Declared lost by staff",
  "libraryStats.part.lossAutomatic": "Declared lost automatically",
  "libraryStats.part.lossNotOnLoan": "Marked lost off loan",
  "libraryStats.part.claimLost": "Declared lost",
  "libraryStats.part.claimWithdrawn": "Claim withdrawn",
  "libraryStats.part.lostInPeriod": "Lost in the period",
  "libraryStats.part.charged": "Charged this period",
  "libraryStats.part.paid": "Paid",
  "libraryStats.part.cancelledFound": "Cancelled when found",
  "libraryStats.part.recordViews": "Records opened",
  "libraryStats.part.refused": "Refused",
  "libraryStats.part.lookupFound": "Found by {catalogue}",
  "libraryStats.part.lookupFailed": "{catalogue} did not answer",
  "libraryStats.metric.fileLoans": "File loans",
  "libraryStats.metric.fileTurnaways": "File borrows refused, every copy out",
  "libraryStats.metric.fileSaturation": "Files fully lent on a day",
  "libraryStats.metric.fileDelivery": "File downloads",
  "libraryStats.metric.fileLoansByBasis": "File loans by rights basis",
  "libraryStats.metric.readerAppUse": "Reader app requests",
  "libraryStats.metric.lcpLicences": "LCP licences issued",
  "libraryStats.metric.filesHeld": "Lendable files held",
  "libraryStats.part.givenBackEarly": "Ended early",
  "libraryStats.part.ranOut": "Ran out",
  "libraryStats.part.limitedFiles": "Files with a copy limit",
  "libraryStats.part.fullDays": "Days fully lent",
  "libraryStats.part.lendableDays": "Days lendable",
  "libraryStats.part.fileLoansStarted": "Loans started",
  "libraryStats.part.unusedLinks": "Links closed unused",
  "libraryStats.part.basisPublicDomain": "Public domain",
  "libraryStats.part.basisOpenLicence": "Open licence",
  "libraryStats.part.basisOwnWork": "Own work",
  "libraryStats.part.basisLicensed": "Licensed",
  "libraryStats.part.feedStart": "Start page",
  "libraryStats.part.feedLoans": "Loans list",
  "libraryStats.part.feedLendable": "Lendable files",
  "libraryStats.part.lcpReturned": "Returned in the reading app",
  "libraryStats.part.lcpRevoked": "Revoked at the server",
  "libraryStats.part.lcpCancelled": "Cancelled at the server",
  "libraryStats.part.lcpExpired": "Expired",
  "libraryStats.part.lcpRevokedByEndpaper": "Revoked by Endpaper",
  "libraryStats.part.lcpUnknown": "No longer held by the server",
  "libraryStats.metric.deviceUptime": "Devices online",
  "libraryStats.metric.lecternUse": "Sign ins at a Lectern",
  "libraryStats.metric.printVolume": "Print jobs sent",
  "libraryStats.metric.printerOffline": "Printers offline while open",
  "libraryStats.metric.visitorDevices": "Lecterns joined",
  "libraryStats.part.lecternSearches": "Searches",
  "libraryStats.part.lecternRequests": "Requests",
  "libraryStats.part.printedByHand": "Sent by hand",
  "libraryStats.part.printLapsed": "Taken by a printer, not printed in time",
  "libraryStats.part.printWait": "Mean wait in the queue",
  "libraryStats.part.passesEnded": "Passes ended",
  "libraryStats.uptime.title": "Lecterns online by day",
  "libraryStats.uptime.caption":
    "Each joined Lectern's share of the day online, from {first}. The darker the cell, the longer it was online.",
  "libraryStats.uptime.none":
    "No Lectern was joined in the whole months of the period.",
  "libraryStats.uptime.device": "Lectern",
  "libraryStats.busy.title": "Busy times at the desk",
  "libraryStats.busy.caption":
    "Loans, returns and renewals by weekday and hour. The usual opening hours are outlined.",
  "libraryStats.busy.partial":
    "Only the whole months inside the period are counted, so this may be short.",
  "libraryStats.busy.none":
    "Nothing was counted at the desk in the whole months of the period.",
  "libraryStats.busy.numbers": "Show the numbers",
  "libraryStats.busy.weekday": "Weekday",
  "libraryStats.visits.title": "Visits entered",
  "libraryStats.visits.year": "Year",
  "libraryStats.visits.month": "Month",
  "libraryStats.visits.whole": "Whole month",
  "libraryStats.visits.notWhole": "not entered",
  "libraryStats.visits.daysCounted": "Days counted",
  "libraryStats.visits.counted": "Sum of the days",
  "libraryStats.visits.remove": "Remove",
  "libraryStats.visits.removeMonth": "Remove the total for {month}",
  "libraryStats.visits.dayForm": "Visits on one day",
  "libraryStats.visits.monthForm": "Visits in one whole month",
  "libraryStats.visits.day": "Day",
  "libraryStats.visits.count": "Visits",
  "libraryStats.visits.save": "Save",
  "libraryStats.visits.removeDay": "Remove this day",
  "libraryStats.visits.import": "Import a door counter's file",
  "libraryStats.visits.importHint":
    "One line a day: the date as YYYY-MM-DD and the count, split by a comma, a semicolon or a tab.",
  "libraryStats.visits.imported": "{days} days set, from {first} to {last}.",
  "libraryStats.visits.couldNotSave": "The visits could not be saved.",
  "libraryStats.visits.countedWhole":
    "This month is counted as one total. Remove the total to count its days.",
  "libraryStats.visits.countedByDay":
    "This month is counted by day. Remove its days to count it as one total.",
  "libraryStats.counter.title": "Door counter",
  "libraryStats.counter.open": "Set up a door counter",
  "libraryStats.counter.close": "Close",
  "libraryStats.counter.hint":
    "A door counter posts its file to this address with its own token as a bearer token. The token opens nothing else, and the server keeps only a digest of it.",
  "libraryStats.counter.address": "Address",
  "libraryStats.counter.token": "Token",
  "libraryStats.counter.none": "No token for a door counter is in force.",
  "libraryStats.counter.inForce":
    "A token was issued on {issued} and works until {ends}.",
  "libraryStats.counter.shownOnce":
    "Copy the token now: it is shown only this once. Issuing another ends this one.",
  "libraryStats.counter.issue": "Issue a token",
  "libraryStats.counter.reissue": "Issue a new token",
  "libraryStats.counter.revoke": "End the token",
  "libraryStats.counter.underProxy":
    "A door counter cannot post where a proxy signs people in.",
  "libraryStats.counter.couldNotSave": "The token could not be changed.",
  "libraryStats.walks.title": "Stocktakes closed in the period",
  "libraryStats.walks.none": "No stocktake was closed in the period.",
  "libraryStats.walks.location": "Location or collection",
  "libraryStats.walks.started": "Started",
  "libraryStats.walks.closed": "Closed",
  "libraryStats.walks.expected": "Expected",
  "libraryStats.walks.seen": "Seen",
  "libraryStats.walks.missing": "Missing",
  "libraryStats.walks.misplaced": "Misplaced",
  "libraryStats.walks.unknown": "Unknown codes",
  "libraryStats.walks.sightings": "Sightings",
  "libraryStats.walks.bySearch": "By search",
  // A report closed before the copies seen were kept: the cell is unknown, not nought.
  "libraryStats.walks.notKept": "Not kept",
  "libraryStats.unchecked.none": "Every location was checked within the year.",
  "libraryStats.unchecked.never": "Never checked",
  "libraryStats.unchecked.last": "Last checked {date}",

  // Both counts ride in parentheses, the pattern `fallback.keepAllForNow`
  // names: inside the sentence they read "the 1 of 1 books". The first says
  // "in a currency" because its count is the copies the totals sum, and the
  // copies priced with no currency are the second line's, not the first's.
  "stats.purchaseTotal":
    "spent on the books priced in a currency ({count} of {total})",
  "stats.pricedWithoutCurrency":
    "Not counted: priced with no currency ({count})",

  // ── Tags ────────────────────────────────────────────────────────────────
  "tags.type": "Type",
  "tags.genre": "Genre",
  "tags.age": "Age",
  "tags.custom": "Your tags",
  "tags.count": "{count}",
  "tags.countWithChosen": "{chosen} of {count}",
  "tags.newLabel": "New tag",
  "tags.newPlaceholder": "Holiday reads",
  "tags.add": "Add a tag",
  // The heading over names typed on the scan form, which have no row yet:
  // there is no book to put them on until it is saved.
  "tags.pending": "Once saved",
  "tags.create": "Create",
  "tags.delete": "Delete {name}",
  // "every book" and not a number, for the reason `customFields.deleteConfirm`
  // above gives. The count this used to carry was `TagOut.book_count`, which is
  // the **reader's** count, and the delete is library wide: an admin was told
  // to take a tag off 3 books when it was on two hundred, and the gap is other
  // members' private books, so no true number can be published here either.
  "tags.deleteConfirm":
    'Delete the tag "{name}"? It comes off every book, for everybody, and cannot be undone.',
  "tags.builtInHint": "Built-in tags cannot be deleted.",

  // ── Login ───────────────────────────────────────────────────────────────
  "login.appName": "Endpaper",
  "login.tagline": "Your personal book catalog",
  "login.signIn": "Sign In",
  "login.createAccount": "Create Account",
  "login.switchToSignIn": "Switch to sign in",
  "login.switchToRegister": "Switch to registration",
  "login.username": "Username",
  "login.password": "Password",
  "login.usernamePlaceholder": "Enter username",
  "login.passwordPlaceholder": "Enter password",
  "login.email": "Email address",
  "login.emailOptional": "optional",
  // `account.email.hint`'s sentence, kept rather than shortened. The first
  // draft cut the "nothing is sent to it yet" clause on the grounds that a
  // registration form is not the place for it, and that was backwards: this is
  // the first and only place a household is **asked** for an address, so it is
  // where the disclosure matters most. Promising a reminder that nothing sends
  // would be the same lie one screen earlier.
  "login.emailHint":
    "Where a reminder addressed to you would go. Nothing is sent to it yet, and you can add it later.",
  "login.emailPlaceholder": "you@example.org",
  "login.pleaseWait": "Please wait...",
  "login.browseCatalogue": "Browse the public catalogue",
  "login.firstAccountAdmin": "The first account created becomes the admin.",
  "login.directoryHint":
    "Sign in with your directory account. Accounts are managed there, not here.",
  "login.failed": "Sign in failed.",
  "login.setBackground": "Set background image",
  "login.changeBackground": "Change background",
  "login.uploading": "Uploading...",
  "login.signingYouIn": "Signing you in",

  // ── Getting back in, and confirming an address ──────────────────────────
  //
  // Two flows on the sign in card, and every string here is written for
  // somebody locked out and irritated. What each says about what it did is the
  // same sentence whether or not the account exists, which is the server's rule
  // rather than a wording choice: a screen that said "no such account" would
  // hand a stranger the household's roster.
  "login.forgotPassword": "Forgotten your password?",
  "login.haveCode": "I have a confirmation code",
  "login.backToSignIn": "Back to sign in",
  "recovery.title": "Get back in",
  "recovery.intro":
    "An admin has to approve this. They will give you a one time code to type in below.",
  "recovery.ask": "Ask an admin",
  // Deliberately says nothing about whether the account exists. The server
  // answers the same either way, and a screen that said more would be the
  // disclosure the route refuses.
  "recovery.asked":
    "If that account exists, an admin has been asked. They will read you a code.",
  "recovery.codeLabel": "One time code",
  "recovery.codePlaceholder": "ABCD-EFGH-JKLM",
  "recovery.newPassword": "New password",
  "recovery.newPasswordPlaceholder": "At least 8 characters",
  "recovery.setPassword": "Set my password",
  "recovery.done": "Your password is set. Sign in with it.",
  "recovery.failed":
    "That code is not usable. Ask an admin to approve a reset.",
  "verify.title": "Confirm your address",
  "verify.intro":
    "Type the code sent to your address. An admin can confirm the account instead, if no mail arrives.",
  "verify.submit": "Confirm",
  "verify.resend": "Send it again",
  "verify.resent":
    "If that account is waiting to be confirmed, a code has been sent.",
  "verify.done": "Your account is confirmed. Sign in.",
  "verify.failed": "That code is not usable. Ask for a new one.",
  "login.registered":
    "Your account is made. Confirm your address with the code we sent, or ask an admin to confirm it.",
  "login.emailRequiredHint":
    "This library confirms new accounts, so an address is needed. A code is sent to it.",
  // Said where the only admin is being created rather than discovered during an
  // incident. A reset is approved by another admin, so the first account has
  // nobody to approve it and the way back is a command line.
  "login.soleAdminWarning":
    "Keep this password safe. A reset is approved by another admin, so the first account in a library has nobody to approve its own.",

  // ── Settings ────────────────────────────────────────────────────────────
  "settings.title": "Settings",
  "settings.saved": "Settings saved.",
  "settings.couldNotLoad": "Could not load the settings.",
  "settings.adminOnly": "Only an admin can change these.",

  // The settings index. A heading and one sentence per route: the sentences
  // are the whole value of that page, because six headings alone would make a
  // household open three screens to find one setting.
  "settings.appearance.title": "Appearance",
  "settings.appearance.summary":
    "The palette, light or dark, the wallpaper, and the language the app speaks.",
  "settings.account.title": "Your account",
  // Deliberately says nothing about other people's addresses, even though an
  // admin finds them behind this link. This sentence is on the settings index,
  // which every member reads, and `MemberAddresses.tsx` returns null rather
  // than a refusal for exactly the reason a summary must not announce the list
  // either. An admin meets the section on the page.
  "settings.account.summary":
    "The address a reminder addressed to you would be sent to.",
  "settings.catalogue.title": "Catalogue sources",
  "settings.catalogue.summary":
    "Where a book's details come from when you scan or search for one.",
  "settings.library.title": "Your library",
  "settings.library.summary":
    "Bringing books in from another service, the covers they arrived without, and facts this library keeps that Endpaper has no column for.",
  "settings.public.title": "Public catalogue",
  "settings.public.summary":
    "Library mode, and whether a reader with no account may search this catalogue. Both are off until you turn them on.",
  "settings.public.modeTitle": "Library mode",
  "settings.public.modeLabel": "Catalogue this library as a library",
  "settings.public.modeHint":
    "Shows the call number, the subject headings and where each record came from, and puts ownership and reading status away. It publishes nothing.",
  "settings.public.modeRepublishes":
    "Publishing is already switched on, so turning this back on republishes the catalogue immediately.",
  "settings.public.publishTitle": "Publishing",
  "settings.public.publishLabel": "Let anyone search this catalogue",
  "settings.public.publishHint":
    "Search and one record per book, readable without an account. Nothing else.",
  "settings.public.publishNeedsMode":
    "Turn on library mode first. A catalogue cannot be published without it.",
  "settings.public.liveNotice": "This catalogue is published.",
  "settings.public.liveLink": "See what a visitor sees",
  "settings.public.indexingLabel": "Let search engines index it",
  "settings.public.indexingHint":
    "Off by default. Publishing a catalogue and inviting a search engine to crawl it are different decisions.",
  "settings.public.confirmTitle": "Publish this catalogue?",
  "settings.public.confirmBody":
    "Anyone who can reach this server will be able to search it and read one record per book, with no account and no password.",
  "settings.public.confirmShown":
    "Shown: title, author, publisher, year, ISBN, language, pages, format, series, description, contents note, tags and classifications.",
  "settings.public.confirmWithheld":
    "Not shown: who owns a book, whether you will lend it, who has read it, where it is shelved, what it cost, and every note a member wrote.",
  "settings.public.confirmPrivate":
    "Private books stay private, and so does everything in the trash.",
  "settings.public.confirmIndexing":
    "Search engines are told to stay away until you allow them separately.",
  "settings.public.confirmAction": "Publish",
  "news.heading": "News from the library",
  "news.title": "Library news",
  "news.explain":
    "News shows on the public catalogue, newest first, ten at a time. Tick the box to show an item on the Lectern too.",
  "news.titleLabel": "Headline",
  "news.bodyLabel": "Text",
  "news.onLectern": "Also on the Lectern",
  "news.alsoOnLectern": "also on the Lectern",
  "news.publish": "Post news",
  "news.none": "No news yet.",
  "settings.protocols.title": "Protocols for other libraries",
  "settings.protocols.sruLabel": "Serve this catalogue over SRU",
  "settings.protocols.sruHint":
    "Another library's software can search the published catalogue at /sru and read its records as MARCXML. It sees exactly what a visitor sees.",
  "settings.protocols.sruNeedsPublishing":
    "Publish the catalogue first. SRU serves only a published catalogue.",
  "settings.protocols.oaiLabel":
    "Let aggregators harvest this catalogue over OAI-PMH",
  "settings.protocols.oaiHint":
    "A union catalogue or aggregator can collect the published records at /oai. It sees the same records a visitor sees, plus the day each one last changed and which have left the catalogue.",
  "settings.protocols.oaiNeedsPublishing":
    "Publish the catalogue first. OAI-PMH serves only a published catalogue.",
  "settings.protocols.oaiNeedsAddress":
    "Enter a repository contact address below first. OAI-PMH shows it to every aggregator.",
  "settings.protocols.oaiAddressLabel": "Repository contact address",
  "settings.protocols.oaiAddressHint":
    "Every aggregator is shown this address. Use a role address rather than a person's.",
  "settings.protocols.oaiAddressSave": "Save address",
  "settings.availability.label":
    "Show whether a book is on the shelf or on loan",
  "settings.availability.hint":
    "Each published record says on the shelf or on loan. A visitor never sees who has a book or when it is due back.",
  "settings.availability.confirmShown":
    "Shown as well: whether each book is on the shelf or on loan, never who has it or when it is due back.",
  "settings.numbers.label": "Publish the library in numbers",
  "settings.numbers.hint":
    "A public page shows each ended year's totals from the yearly return: loans, renewals, active users, visits, additions, withdrawals and stock. Never a title, a patron or money, and never the year in progress.",
  "settings.numbers.confirmShown":
    "Shown as well: each ended year's totals from the yearly return, never a title, a patron or money.",
  "settings.numbers.link": "Open the library in numbers",
  "settings.newArrivals.label": "Show new on the shelf",
  "settings.newArrivals.hint":
    "A public page lists the titles added most recently, newest first. It shows no date and only books the catalogue already shows.",
  "settings.lending.title": "Lending",
  "settings.lending.summary":
    "Reminders for books that are late, and where they are sent.",
  "settings.data.title": "Data and accounts",
  "settings.data.summary":
    "The whole library out and back in again, and accounts for seeing it the way an ordinary member does.",
  "settings.devices.title": "Devices",
  "settings.devices.summary":
    "The phones and computers joined to the library, when each was last seen, and the printers each one has.",
  "settings.about.summary":
    "Which version is running, where the source is, and how to support the project.",

  // ── Your account ────────────────────────────────────────────────────────
  // One field today, and the hint says what it is for rather than promising a
  // reminder: nothing sends to this address yet, so a sentence implying one
  // would be a lie the household finds out about a week later.
  "account.email.title": "Email address",
  "account.email.hint":
    "Where a reminder addressed to you would go. Nothing is sent to it yet: overdue reminders go to the household mailbox.",
  "account.email.yours": "Your address",
  "account.email.placeholder": "you@example.org",
  "account.email.none": "None set.",
  // For an account that arrived from a directory carrying no address.
  // `editable` is true for it and for a local account alike, so without this
  // the one member who was never asked for an address reads the same sentence
  // as the one who chose not to give one.
  //
  // **Third person, because `AddressField` has two render sites**: the member's
  // own field and one row per member in the admin list. "Your directory" is the
  // wrong person on the second, and the admin may be local while the member is
  // not. `account.email.fromDirectory` below is the same sentence's read only
  // twin and had the same flaw before this.
  "account.email.noneFromDirectory":
    "None set. The directory supplies none, so it can be set here.",
  "account.email.fromDirectory":
    "This comes from the directory. Change it there.",
  "account.email.directoryRefused":
    "That address is the directory's to set, so it was not changed here.",
  "account.email.couldNotSave": "The address could not be saved.",
  "account.reports.title": "Report mail",
  "account.reports.hint":
    "Reports of the library's figures, mailed to your address above as this library knows it: confirmed, or taken as given where accounts need no confirming or a directory owns the address. Each counts people and never names one.",
  "account.reports.monthly": "Monthly report",
  "account.reports.monthlyHint":
    "From the 1st: the month closed beside the month before and a year ago, overdue loans, fees, the titles lent most and the system's state.",
  "account.reports.weekly": "Weekly report",
  "account.reports.weeklyHint":
    "From Monday: the week's loans and returns, and the pickups ready, holds waiting and loans overdue now.",
  "account.reports.yearly": "Yearly report",
  "account.reports.yearlyHint":
    "From 2 January: the year closed beside the year before, with a spreadsheet file attached.",
  "account.reports.couldNotSave": "The report mail could not be saved.",
  "account.members.title": "Member addresses",
  "account.members.hint":
    "So you can find the empty one, or the typo, when somebody's reminders go nowhere.",

  // ── What has been done to your own account ──────────────────────────────
  //
  // The member's half of an admin confirmed reset. A reset that left no mark
  // would be indistinguishable from a quiet takeover, so the account says who
  // approved one and when, permanently.
  "account.security.title": "Your account's history",
  "account.security.hint":
    "A password reset has to be approved by an admin, and the account keeps a record of who approved it.",
  "account.security.noReset":
    "No password reset has been approved for this account.",
  "account.security.reset":
    "Your password was reset on {date}, approved by {name}.",
  "account.security.resetUnknown": "Your password was reset on {date}.",
  "account.security.confirmedBy":
    "An address on this account was confirmed by {name}.",
  "account.security.confirmedByEmail":
    "An address on this account was confirmed by a code sent to it.",
  "account.security.notAsked":
    "This account was never asked to confirm an address.",
  "account.security.directory":
    "A directory signs this account in, so there is no address for this library to confirm.",

  // ── KOReader sync ───────────────────────────────────────────────────────
  //
  // The member's sync password on the account page, and the documents their
  // devices reported on each book's page.
  "kosync.title": "KOReader sync",
  "kosync.hint":
    "KOReader on your e-reader can keep your place across devices and record your reading here. In KOReader, open Progress sync, choose a custom sync server, and log in with these details.",
  "kosync.server": "Server",
  "kosync.username": "Username",
  "kosync.password": "Password",
  "kosync.none": "You have no sync password yet.",
  "kosync.since": "Your sync password was made on {date}.",
  "kosync.shownOnce":
    "Copy the password now: it is shown only this once. Making a new one signs out every device using the old one.",
  "kosync.mint": "Make a sync password",
  "kosync.remint": "Make a new sync password",
  "kosync.revoke": "Sign out every device",
  "kosync.waiting":
    "Documents waiting for a book: {count}. Open the book and link them there.",
  "kosync.couldNotSave": "The sync password could not be changed.",
  "kosync.book.title": "KOReader",
  "kosync.book.linked": "Linked to this book",
  "kosync.book.waiting": "Waiting for a book",
  "kosync.book.link": "This book",
  "kosync.book.unlink": "Unlink",
  "kosync.book.document": "{name}, {percent}% on {device}, {date}",
  "kosync.book.unnamed": "A document",
  "kosync.book.couldNotSave": "The link could not be saved.",

  // ── Readwise ──────────────────────────────────────────────────────────────
  //
  // The member's Readwise token and the pull it allows, on the account page.
  "readwise.title": "Readwise highlights",
  "readwise.hint":
    "Endpaper can fetch your highlights from Readwise once a day. They arrive private, on the book they belong to. Only your token and Readwise's own references are sent to Readwise; nothing from your library goes back. Your token is at readwise.io/access_token.",
  "readwise.token": "Readwise access token",
  "readwise.save": "Save token",
  "readwise.replace": "Replace token",
  "readwise.remove": "Remove token",
  "readwise.sync": "Fetch now",
  "readwise.none": "No Readwise token is saved.",
  "readwise.notYet":
    "A token is saved. Highlights are fetched once a day, or now with the button.",
  "readwise.lastRun": "Last fetched on {date}: {outcome}",
  "readwise.outcome.synced": "everything arrived.",
  "readwise.outcome.incomplete":
    "only part arrived. The rest comes with the next fetch.",
  "readwise.outcome.tokenRefused":
    "Readwise refused the token. Save a new one.",
  "readwise.outcome.rateLimited":
    "Readwise asked to wait. The next fetch tries again.",
  "readwise.outcome.unavailable": "Readwise could not be reached.",
  "readwise.outcome.unreadable":
    "the saved token can no longer be read here. Save it again.",
  "readwise.pulled": "New: {created}. Changed: {updated}. Removed: {deleted}.",
  "readwise.waiting":
    "Books in Readwise that match no single book here: {count}. Their highlights arrive once exactly one book in the library matches, by its ASIN or its title and author.",
  "readwise.waitingBook": "{title}, {author}",
  "readwise.couldNotSave": "The token could not be saved.",
  "readwise.couldNotSync": "The highlights could not be fetched.",

  "theme.hint": "Saved to your account, so it follows you between devices.",
  "theme.light": "Light",
  "theme.dark": "Dark",
  "theme.system": "Follow system",
  "theme.systemHint": "Matches whatever your phone or computer is set to.",
  "theme.wallpaperOff":
    "The wallpaper is off because your system asks for more contrast.",
  "theme.summary": "{palette}, {mode}, {wallpaper}",
  "theme.change": "Choose a palette, light or dark, and a wallpaper",

  "appearance.title": "Palette and wallpaper",
  "appearance.intro":
    "Everything here applies as you pick it and saves to your account.",
  "appearance.preview": "Your library, with this look",
  "appearance.previewEmpty":
    "No books are loaded on this device right now, so there is nothing real to preview. Visit your library and come back.",
  "appearance.mode": "Light and dark",
  "appearance.palette": "Palette",
  "appearance.paletteName.morocco": "Morocco",
  "appearance.paletteName.emerald": "Emerald Green",
  "appearance.paletteName.mauveine": "Mauveine",
  "appearance.paletteName.cyanotype": "Cyanotype",
  "appearance.attribution": "Colours from {source}.",
  "appearance.attributionOwn": "This project's own colours.",
  "appearance.constructedLight":
    "{palette} publishes no light theme. This one is built here from colours it does publish.",
  "appearance.constructedDark":
    "{palette} publishes no dark theme. This one is built here from colours it does publish.",
  "appearance.wallpaper": "Wallpaper",
  "appearance.wallpaperNone": "None",
  "appearance.wallpaperNoneHint": "A plain page.",
  "appearance.wallpaperSurprise": "Surprise me",
  "appearance.wallpaperSurpriseHint": "A different one every visit.",
  "appearance.family.morris": "William Morris",
  "appearance.family.papers": "Decorated papers",
  "appearance.family.ornament": "Other traditions",
  "appearance.licences": "Where these come from",
  "appearance.licencesPalettes":
    "The palettes below are used under the MIT licence, with their values taken from each project's own repository. None of these projects endorses this one.",
  "appearance.licencesMorris":
    "The Morris pattern names identify the historical designs the drawings are after. This project is not affiliated with, or endorsed by, Morris & Co.",
  "appearance.licencesSoftware":
    "Endpaper is built on other people's open source software, and ships their licences:",
  "appearance.licencesThirdParty": "Third party notices",
  "appearance.licencesEngine":
    "The printed ISBN reader's text recognition engine",
  "settings.language": "Language",
  "settings.languageHint": "Applies to you on this device.",
  "settings.defaultLanguage": "Default language for new visitors",
  "settings.language.en": "English",
  "settings.language.de": "German",

  "settings.googleBooks": "Google Books",
  "settings.googleBooksEnable": "Enable extra book details",
  "settings.googleBooksHint":
    "Adds a button on each book that fills in page count, language and categories.",
  "settings.apiKey": "API key",
  "settings.apiKeyPlaceholder": "Paste a new key to replace the stored one",
  "settings.apiKeySet": "A key is stored ({preview}).",
  "settings.apiKeyMissing": "No key stored yet.",
  "settings.apiKeyClear": "Remove stored key",
  "settings.apiKeyFromEnv":
    "This key is supplied by the server's configuration, so it cannot be changed or shown here. Change GOOGLE_BOOKS_API_KEY where the app is deployed.",
  "settings.apiKeyHelp": "How do I get a key?",
  "settings.apiKeyHint":
    "Create one in the Google Cloud console and enable the Books API for it. The key is never shown again after saving.",

  // ── Catalogue logins, and the key that protects them ────────────────────
  //
  // The cost sentence appears beside the field rather than only in the docs,
  // because losing the key is the failure this whole feature is shaped around
  // and the person who has to act on it is standing here.
  "settings.catalogueLogins": "Catalogue logins",
  "settings.catalogueLoginsHint":
    "Some national libraries answer only to an account. A login is stored encrypted and is sent to that catalogue and nowhere else. Not all of them offer an encrypted connection, so use a login that opens nothing but the catalogue.",
  "settings.credentialUsername": "Username",
  "settings.credentialPassword": "Password",
  "settings.credentialSet": "A login is stored ({preview}).",
  "settings.credentialMissing": "No login stored.",
  "settings.credentialSave": "Save login",
  "settings.credentialClear": "Remove stored login",
  "settings.credentialFromEnv":
    "This login is supplied by the server's configuration, so it cannot be changed or shown here. Change {variable} where the app is deployed.",
  // Says only that it cannot be read. For three of the four causes the remedy
  // is on the key and brings every login back at once, so the diagnosis lives
  // in the key section rather than being guessed at here.
  "settings.credentialUnreadable":
    "A login is stored for this catalogue and cannot be read. See the encryption key below.",
  "settings.credentialFromEnvBroken":
    "{variable} is set to something that is not a username and a password separated by a colon, so no login is being sent.",
  // **Says it is not this library's own login, and points at the one control
  // that replaces it.** A shipped default an admin mistakes for something they
  // configured is the one confusion this feature can create, so the line names
  // where the login came from rather than reporting a stored one. It may not
  // send anybody to the picker below: a catalogue that already has a login is
  // not among its options, which is the rule for a stored login too.
  "settings.credentialShipped":
    "This catalogue publishes a login for everyone to use, and Endpaper is using it. If this library has an account of its own here, use the button beside this line to enter it instead.",
  "settings.credentialUseOwn": "Use this library's own login",

  "settings.credentialKey": "Encryption key",
  "settings.credentialKeyHint":
    "Catalogue logins and the secrets in these settings (the Google Books key, the webhook secret, the mail password and the Telegram bot token) are encrypted with this key. It is never written to the database, so a backup carries secrets nobody can read without it.",
  "settings.credentialKeyCost":
    "If this key is lost or replaced, every catalogue login and settings secret stored here has to be entered again. Restoring a backup onto another machine needs the recovery phrase.",
  "settings.credentialKeyMissing":
    "No encryption key yet, so no login or settings secret can be stored.",
  "settings.credentialKeyPresent": "A key is in place, held in {location}.",
  "settings.credentialKeyLocationEnv": "the server's configuration",
  "settings.credentialKeyLocationKeychain": "this machine's keychain",
  "settings.credentialKeyLocationFile": "a file on this machine",
  // Names them as well as counting them. The count is read off the table and
  // a stored login can name a catalogue this build's roster no longer has, so
  // a bare number could point at something the list above does not show.
  // **Names the two ways out without claiming which applies.** `unreadable`
  // covers a missing key, a rotated key, a key-level refusal and a damaged row.
  // The phrase answers the first two, nothing but removal answers the last, and
  // the backend keeps `WrongKeyGeneration` and `UnreadableCredential` apart on
  // purpose. A sentence promising the phrase would collapse the distinction the
  // generation tag exists to maintain.
  "settings.credentialKeyUnreadable":
    "{count} stored logins cannot be read as things stand. Enter the recovery phrase, or remove them.",
  // A whole phrase for one, as `public.resultCountOne`: no plural engine here.
  "settings.credentialKeyUnreadableOne":
    "1 stored login cannot be read as things stand. Enter the recovery phrase, or remove it.",
  "settings.credentialKeyUnreadableSettings":
    "{count} settings secrets cannot be read as things stand. Enter the recovery phrase, or enter each again where it is set.",
  "settings.credentialKeyUnreadableSettingsOne":
    "1 settings secret cannot be read as things stand. Enter the recovery phrase, or enter it again where it is set.",
  "settings.secretUnreadable":
    "Stored under a different encryption key and cannot be read. Enter it again, or enter the recovery phrase.",
  "settings.credentialKeyForget": "Discard this key",
  "settings.credentialKeyForgetHint":
    "Only if the recovery phrase is lost. Every login and settings secret stored under this key has to be entered again afterwards.",
  "settings.credentialKeyCreate": "Create an encryption key",
  "settings.credentialKeyShownOnce":
    "Write these 24 words down now and keep them somewhere safe. They are the key, so this is the only time they are shown.",
  "settings.credentialKeyPhraseTitle": "Your recovery phrase",
  "settings.credentialKeyDone": "I have written it down",
  "settings.credentialKeyRestore": "Enter a recovery phrase",
  "settings.credentialKeyRestoreHint":
    "Type the 24 words in the order you wrote them. Capitals and extra spaces do not matter, and a wrong word is refused rather than accepted.",
  "settings.credentialKeyRestoreSave": "Use this phrase",
  "settings.credentialAdd": "Add a login for",
  "settings.credentialAddChoose": "Choose a catalogue",
  "settings.credentialChange": "Change login",
  "settings.credentialNeedsKeyFirst":
    "Make an encryption key below before storing a login.",
  "settings.credentialKeyDismissConfirm":
    "These words will not be shown again. Have you written them down?",

  "settings.testAccounts": "Test accounts",
  "settings.testAccountsHint":
    "Accounts with a password you set, for seeing the library the way an ordinary member sees it. They are never admins, and they are not offered at the login screen.",
  "settings.testAccountsReturnProxy":
    "To come back, choose Return to my account in the menu.",
  "settings.testAccountsReturnToken":
    "To come back, sign in again with your own account.",
  "settings.testAccountsEmpty": "No test accounts yet.",
  "settings.testAccountsCreate": "Create test account",
  "settings.testAccountsCreateFailed": "Could not create that account.",
  "settings.testAccountsPasswordPlaceholder": "Password, at least 8 characters",
  // The label and the placeholder differ, as they do on the two fields beside
  // this one: a screen reader announces both, and identical words are heard
  // twice for one box.
  "settings.testAccountsAddress": "Email address for this account, optional",
  "settings.testAccountsAddressPlaceholder": "Email address (optional)",
  "settings.testAccountsAddressHint":
    "Nothing is sent to it yet. Overdue reminders go to the household mailbox.",
  "settings.testAccountsSwitch": "Switch",
  "settings.testAccountsSwitchTo": "Switch to {name}",
  "settings.testAccountsSwitchFailed": "Could not switch to that account.",
  "settings.testAccountsPasswordFor": "Password for {name}",

  // ── Account recovery and confirmation, the admin's half ─────────────────
  "settings.openToOutsiders":
    "Accounts are open to people outside the household",
  "settings.openToOutsidersHint":
    "On, a new account must confirm its address before it can sign in. It changes nothing for the accounts already here.",
  "settings.resetRequests": "Password reset requests",
  "settings.resetRequestsHint":
    "A member asked to be let back in. Approving one produces a code you read out to them, shown once. Nothing here can start a reset: only the member can.",
  "settings.resetRequestsEmpty": "Nobody is waiting.",
  "settings.resetRequestsFailed": "Could not act on that request.",
  "settings.resetRequestsAsked": "Asked {date}",
  "settings.resetRequestsApprovedBy": "Approved by {name}",
  "settings.resetRequestsApprove": "Approve",
  "settings.resetRequestsApproveFor": "Approve a reset for {name}",
  "settings.resetRequestsDecline": "Decline",
  "settings.resetRequestsDeclineFor": "Decline the reset for {name}",
  "settings.resetRequestsCodeExpires": "The code stops working at {time}.",
  "settings.resetRequestsCodeFor":
    "Read this code to {name}. It is shown once and stops working at {time}.",
  "settings.stations": "Scanning stations",
  "settings.stationsHint":
    "Join a phone or a second desk as a scanning station. It acts as the member you choose, can use the scan page and nothing else, and every book it adds is public.",
  "settings.stationsEmpty": "No stations yet.",
  "settings.stationsFailed": "Could not change that station.",
  "settings.stationsMember": "Acts as",
  "settings.stationsLabel": "Station name",
  "settings.stationsLabelPlaceholder": "Shelf phone",
  "settings.stationsShow": "Show a code",
  "settings.stationsConfirm":
    "The code joins one device as {name}, for the scan page only, until you revoke it, a restore ends it, or 30 days pass. Show it only to that device, never on a screen the public can see.",
  "settings.stationsConfirmShow": "Show the code",
  "settings.stationsCancel": "Cancel",
  "settings.stationsQr": "Code that joins {name}",
  "settings.stationsScan":
    "Scan this with the station's camera. It joins the station as {name}, works once and stops working at {time}.",
  "settings.stationsPending": "Waiting for the code to be scanned",
  "settings.stationsEnrolled": "Joined {date}, acts as {name}",
  "settings.stationsEnded":
    "Ended by a restore or by time. Show a new code to use it again.",
  "settings.stationsRevoke": "Revoke",
  "settings.stationsRevokeFor": "Revoke {name}",
  "settings.stationsKind": "What the code joins",
  "settings.stationsKindStation": "Scanning station",
  "settings.stationsKindLectern": "Lectern for visitors",
  "settings.stationsLecternConfirm":
    "The code joins one computer as a Lectern. It shows the catalogue in the building to whoever stands at it, and nothing else, until you revoke it, a restore ends it, or 90 days pass. Show it only to that computer, never on a screen the public can see.",
  "settings.stationsLecternScan":
    "Open this address on the Lectern, or scan the code with its camera. It works once and stops working at {time}.",
  "settings.stationsLecternEnrolled": "Lectern, joined {date}, pass ends {end}",
  "settings.devicesUnderProxy":
    "No device joins while a proxy signs people in to this library, so there is nothing to list here.",
  "settings.devicesTitle": "A device asking to join",
  "settings.devicesHint":
    "A device that asked for an admin shows a code. Type it here to see what the device says it is before joining it.",
  "settings.devicesCode": "The code the device shows",
  "settings.devicesFind": "Find the device",
  "settings.devicesFailed": "Could not join that device.",
  "settings.devicesApproved": "{name} is joined.",
  "settings.devicesAskedStation":
    "Asks to be a scanning station, from {address}. The ask lapses at {time}.",
  "settings.devicesAskedLectern":
    "Asks to be a Lectern, from {address}. The ask lapses at {time}.",
  "settings.devicesApprove": "Join this device",
  "settings.devicesOnline": "Online now",
  "settings.devicesLastSeen": "Last seen {ago}",
  "settings.devicesNeverSeen": "Not seen since it joined",
  "settings.devicesPrinterChip": "{name}, {load}",
  "settings.devicesWriteFailed": "Could not change that device.",
  "settings.devicesName": "Name",
  "settings.devicesRename": "Rename",
  "settings.devicesReported": "What it reports",
  "settings.devicesReportedNever": "It has not reported itself yet.",
  "settings.devicesReportedAt": "Reported {ago}",
  "settings.devicesBrowser": "Browser: {browser}",
  "settings.devicesBrowserUnknown": "Browser: not said",
  "settings.devicesCameras": "Cameras: {count}",
  "settings.devicesCamerasUnknown": "Cameras: not said",
  "settings.devicesWedge": "Scanner input last seen {ago}",
  "settings.devicesWedgeNever": "No scanner input seen",
  "settings.devicesUsb": "USB printers: {printers}",
  "settings.devicesUsbNone": "USB printers: none found",
  "settings.devicesUsbUnknown": "USB printers: not said",
  "settings.devicesPrinters": "Printers",
  "settings.devicesPrintersNone": "No printer declared.",
  "settings.devicesPrinterName": "Printer name",
  "settings.devicesPrinterLoad": "Loaded with",
  "settings.devicesPaper": "{size} paper",
  "settings.devicesDeclare": "Declare a printer",
  "settings.devicesRemove": "Remove",
  "settings.devicesRemoveFor": "Remove {name}",
  // The device landing: what a signed out browser on a library install sees
  // first. Each door says what it is for and who has to be there.
  "landing.title": "How is this device used?",
  "landing.hint": "Sign in, or set this device up for the library.",
  "landing.staff": "Staff sign in",
  "landing.staffHint": "Sign in with an account of this library.",
  "landing.station": "This is a scanning station",
  "landing.stationHint":
    "A phone or tablet at the shelves or the desk, for scanning books.",
  "landing.lectern": "This is a Lectern",
  "landing.lecternHint": "A computer where visitors search the catalogue.",
  "landing.needsAdmin": "An admin joins it",
  "landing.stationSteps":
    "Or an admin in the room opens Settings, Data and accounts, and shows a code for a scanning station there. Scan that code with this device's camera. It works once, for a few minutes.",
  "landing.lecternSteps":
    "Or an admin in the room opens Settings, Data and accounts, and shows a code for a Lectern there. Open the address it carries on this computer. It works once, for a few minutes.",
  "landing.askHint":
    "An admin anywhere can join this device: it shows a code, which the admin types in Settings, Data and accounts.",
  "landing.askLabel": "A name for this device",
  "landing.ask": "Ask an admin",
  "landing.asking": "Asking",
  "landing.askWaiting":
    "Give this code to an admin. This page carries on by itself once they join the device.",
  "landing.askCode": "Code {code}",
  "landing.askAgain": "Ask again",
  "landing.askLapsed":
    "No admin joined this device in time. Ask again for a new code.",
  "landing.askBusy": "Too many devices are asking now. Try again later.",
  "landing.askNotHttps":
    "A device can ask to be joined only when this library is served over HTTPS.",
  "landing.askUnderProxy":
    "Devices are not joined while a proxy signs people in to this library.",
  "landing.askFailed": "Could not ask an admin. Try again.",
  "landing.back": "Back to the choices",
  "landing.otherWays": "Use this device another way",
  "station.joining": "Joining this device as a scanning station",
  "station.noCode":
    "This address carries no code. Scan the code an admin shows you.",
  "station.notHttps":
    "A scanning station needs this library to be served over HTTPS.",
  "station.underProxy":
    "Stations are not available while a proxy signs people in to this library.",
  "station.refused":
    "This code does not join a station. Ask an admin to show a new one.",
  "station.banner": "Scanning station: {label}",
  "station.leave": "Leave this station",
  "station.leaveFailed": "Could not leave. Try again.",
  "station.ended":
    "This station no longer works. Ask an admin to join it again.",
  "station.signInInstead": "Sign in as yourself",
  "station.modes": "What this station shows",
  "station.scanning": "Scanning",
  "station.catalogue": "Catalogue",
  "station.pickups": "Pickups",
  "station.findUsbPrinter": "Find a USB printer",
  "lectern.joining": "Joining this computer as a Lectern",
  "lectern.noCode":
    "This address carries no code. Open the address an admin shows you.",
  "lectern.notHttps": "A Lectern needs this library to be served over HTTPS.",
  "lectern.underProxy":
    "Lecterns are not available while a proxy signs people in to this library.",
  "lectern.refused":
    "This code does not join a Lectern. Ask an admin to show a new one.",
  "lectern.notJoined":
    "This computer is not a Lectern. An admin joins it from Settings.",
  "lectern.passEnded": "This terminal's pass has ended. Please tell the staff.",
  "lectern.pass": "{label}, pass ends {date}",
  "lectern.welcome": "Welcome screen",
  "lectern.myCard": "My card",
  "lectern.patronForgot": "Forgot your password? Please ask at the desk.",
  "lectern.patronIdle":
    "This card signs out after {seconds} seconds without use, and {minutes} minutes after signing in.",
  "lectern.stillThere": "Still there?",
  "lectern.stillThereText": "This card signs out in {seconds} seconds.",
  "lectern.stillHere": "I am still here",
  "lectern.ask.open": "Ask for this title",
  "lectern.ask.cardLabel": "Library card number",
  "lectern.ask.send": "Send",
  "lectern.ask.sending": "Sending...",
  "lectern.ask.sent":
    "Thank you. The card's holder hears by mail what became of the request.",
  "lectern.ask.mistyped": "That is not a library card number. Please check it.",
  "lectern.ask.tooMany":
    "This Lectern takes no more requests just now. Please ask at the desk.",
  "lectern.ask.failed":
    "The request did not go through. Please ask at the desk.",
  "refusedRequests.line": "{date}: {why}",
  "refusedRequests.card_expired": "the card had expired",
  "refusedRequests.patron_blocked": "the card was blocked from borrowing",
  "refusedRequests.fee_blocked": "fees were owed on the card",
  "refusedRequests.request_limit": "the limit of open requests was reached",
  "refusedRequests.already_requested": "the title was asked for already",
  "refusedRequests.already_has_it": "the title was out on this card already",
  "refusedRequests.not_holdable": "the title is not lent",
  "refusedRequests.no_copy_in": "no copy could be put aside",
  "refusedRequests.unseen": "A title you cannot see",
  "catalogueFilters.label": "Narrow the catalogue",
  "catalogueFilters.anyTag": "Any tag",
  "catalogueFilters.anyFormat": "Any format",
  "catalogueFilters.anySeries": "Any series",
  "catalogueFilters.anyLanguage": "Any language",
  "visit.search": "Search the catalogue...",
  "visit.searchLabel": "Search the catalogue",
  "visit.copyIn": "Only titles on the shelf now",
  "visit.copiesIn": "{in} of {copies} in",
  "visit.noCopies": "No copy on the shelves",
  "visit.places": "Shelf: {places}",
  "visit.callNumbers": "Call number: {numbers}",
  "visit.closedTitle": "No catalogue here",
  "visit.closedHint":
    "The catalogue in the building answers only while library mode is on.",
  "settings.verification": "Account confirmation",
  "settings.verificationHint":
    "Confirming an account says that the address on it belongs to that person. It is recorded with your name on it.",
  "settings.verificationConfirm": "Confirm",
  "settings.verificationConfirmFor": "Confirm the account {name}",
  "settings.verificationFailed": "Could not confirm that account.",
  "settings.verificationWaiting": "Waiting to be confirmed",
  "settings.verificationNoAddress": "No address, so no code can be sent.",
  "settings.verificationElsewhere":
    "Signed in by a directory, nothing to confirm here.",
  "settings.verificationBySomebody": "Confirmed by {name}",
  "settings.verificationByEmail": "Confirmed by a code sent to an address",
  "settings.verificationNotAsked": "Confirmed, because nobody was asked",

  // ── Overdue reminders ───────────────────────────────────────────────────
  //
  // A generic webhook rather than one chat service, so the strings name the
  // shape rather than a brand.
  "settings.overdue": "Overdue reminders",
  "settings.overdueEnable": "Send the reminder to a webhook",
  "settings.overdueHint":
    "Endpaper looks every hour and sends one message naming the loans it is chasing, on every channel switched on. An hour with nothing to chase sends nothing.",
  "settings.overduePrivacyNote":
    "Private books are never included, on any channel. Every channel here goes to a place with no single account behind it, so a private title would be readable by everyone who reads it. Overdue private books are still shown to their owner in the loans list.",
  "settings.overdueUrl": "Webhook address",
  "settings.overdueUrlPlaceholder": "https://example.org/hooks/books",
  "settings.overdueSecret": "Signing secret",
  "settings.overdueSecretPlaceholder":
    "Paste a new secret to replace the stored one",
  "settings.overdueSecretShow": "Show the signing secret",
  "settings.overdueSecretHide": "Hide the signing secret",
  "settings.overdueSecretSet": "A secret is stored ({preview}).",
  "settings.overdueSecretMissing":
    "No secret stored. Set one and the receiver can check the message really came from here.",
  "settings.overdueSecretClear": "Remove stored secret",
  "settings.overdueDays": "Days between reminders for the same loan",
  "settings.overdueDaysHint":
    "A loan is chased again once this many days have passed since the last reminder.",
  "settings.overdueUrlSave": "Save address",
  "settings.overdueSecretSave": "Save secret",
  "settings.overdueDaysSave": "Save interval",
  "settings.overdueInboxLine": "Add the desk's counts to the reminder",
  "settings.overdueInboxLineHint":
    "While anything is to fetch or to fill, the reminder says how many of each, and the reminder's channels are sent the two numbers by themselves whenever they change: numbers only, never a title.",
  "settings.overdueSendNow": "Send now",
  "settings.overdueSending": "Sending...",
  "settings.overdueSent": "Sent, covering {count} loans.",
  "settings.overdueNothingSent": "Nothing was sent.",
  // One per reason the server can give. A refused webhook and a quiet week used
  // to be the same sentence here, which is the confusion the button exists to
  // clear up.
  "settings.overdueNotSentDisabled":
    "Nothing was sent: overdue reminders are switched off.",
  "settings.overdueNotSentNoUrl":
    "Nothing was sent: no webhook address is stored.",
  "settings.overdueNotSentNothingDue": "Nothing was sent: nothing is overdue.",
  "settings.overdueNotSentUnreachable":
    "The webhook could not be reached, so nothing was sent. The loans will be chased again on the next attempt.",
  "settings.overdueSkippedPrivate": "{count} private books were left out.",
  "settings.overdueNotSentMisconfigured":
    "Nothing was sent: a channel is switched on and its settings cannot be used. The message below says which.",
  "settings.overdueNotSentInAppOnly":
    "Nothing was sent outward: the in app notice is the only channel switched on, and every member reads it in the library.",
  "settings.overdueNotSentUnexpected":
    "Nothing was sent: a channel failed in a way the app did not expect. The message below says which, and the server log names the cause.",
  // One line per channel that was tried, because "sent" over three channels
  // hides the one that failed, and the loans were still stamped.
  "settings.overdueSenderInApp": "In the app",
  "settings.overdueSenderWebhook": "Webhook",
  "settings.overdueSenderEmail": "Email",
  "settings.overdueSenderTelegram": "Telegram",
  "settings.overdueSenderSent": "{sender}: sent.",
  "settings.overdueSenderFailed": "{sender}: {detail}",
  // Fragments, not sentences. The whole-run wording above named the webhook in
  // every row, and pointed at "the message below" from inside it.
  "settings.overdueRowDisabled": "switched off.",
  "settings.overdueRowNoUrl": "no address is stored.",
  "settings.overdueRowNothingDue": "nothing to send.",
  "settings.overdueRowUnreachable":
    "could not be reached. It will be tried again.",
  "settings.overdueRowMisconfigured": "its settings cannot be used.",
  "settings.overdueRowInAppOnly": "nothing to send outward.",
  "settings.overdueRowUnexpected":
    "failed in a way the app did not expect. The server log names the cause.",
  "settings.overdueRowNothingSent": "nothing was sent.",

  // ── The patron's own overdue notice (#24) ───────────────────────────────
  //
  // One mail per patron about the loans that patron holds. It goes to the
  // borrower, so it names a private book they hold (owner, 2026-11-22).
  "settings.overdueSenderPatronMail": "Patron email",
  "settings.overdueSenderPickupReady": "Ready to collect email",
  "settings.overdueSenderPickupLapsing": "Goes back soon email",
  "settings.overdueSenderDueSoon": "Due soon email",
  "settings.overdueSenderExpiry": "Registration ends email",
  "settings.overdueSenderAutoRenewal": "Automatic renewal email",
  "settings.overdueNotSentNoAddress":
    "Nothing was sent: a patron with an overdue loan has no usable email address. Add one to their record, or switch the patron email off.",
  "settings.overdueRowNoAddress": "a patron has no usable email address.",
  "settings.patronMail": "Email to each patron",
  "settings.patronMailEnable":
    "Email each patron about their own overdue loans",
  "settings.patronMailHint":
    "One message to each patron, at the address on their record, listing only the loans that patron holds. It uses the mail server above, and a loan is chased at most once per reminder interval. The first run mails every patron with a loan overdue, however long ago it fell due. Switching library mode on turns this and the household email on, once, unless you have set either yourself; switching it off changes neither.",
  "settings.public.modeTurnsOnNotices":
    "The first time it is switched on, it also turns on the overdue emails to each patron and to the household, unless you have set them yourself. Both are under Lending.",
  "settings.patronMailPrivacyNote":
    "This one goes to the patron holding the book, so it names a private book they borrowed, and never anybody else's loan. A patron with no email address is reported here rather than skipped.",
  "settings.pickupMailEnable":
    "Email each patron when a copy put aside for them is ready",
  "settings.pickupMailHint":
    "One message, once, at the address on their record, naming each copy waiting for them at the desk and the last day to collect it. It names a private book too, since the copy is put aside for that patron alone, and never anybody else's. It uses the mail server above. A patron with no usable address is not told, and that is reported here. Library mode does not turn this on. The same switch sends a reminder before a copy goes back on the shelf, to a patron already told it is ready.",
  "settings.pickupLapsingDays":
    "Days before a copy goes back to remind the patron",
  "settings.pickupLapsingDaysHint":
    "A copy whose ready email went out within this many days of its last day is not reminded again, since that email named the day.",
  "settings.dueSoonMailEnable": "Email each patron before their loans fall due",
  "settings.dueSoonMailHint":
    "One message to each patron, at the address on their record, naming each loan falling due and its date. A loan is named once; a renewal names it again with its new date. It names a private book too, since the patron holds it, and never anybody else's. Never sent for a reading room loan. It uses the mail server above. Library mode does not turn this on.",
  "settings.dueSoonDays": "Days before the due date to email the patron",
  "settings.dueSoonDaysHint":
    "A loan already overdue is left to the overdue email. A loan lent for fewer days than this is told within an hour of checkout.",
  "settings.expiryMailEnable":
    "Email each patron before their registration ends",
  "settings.expiryMailHint":
    "One message to each patron, at the address on their record, 30 days before their registration ends. A patron with no address on record is passed over. Each end is named once; a renewal names the new end when it nears. It uses the mail server above. Library mode does not turn this on.",
  "settings.daysSave": "Save days",
  "settings.holds.title": "Holds",
  "settings.holds.pauseMaxDays": "Longest pause of a hold, in days",
  "settings.holds.pauseMaxDaysHint":
    "A patron, or an admin for them, may pause a hold this many days ahead at most. A paused hold keeps its place in line, so a long pause holds up everyone behind it.",
  "settings.reshelving.title": "Returns",
  "settings.reshelving.hours": "Hours a returned copy is being reshelved",
  "settings.reshelving.hoursHint":
    "For this many hours after a return the desk shows the copy as being reshelved rather than on the shelf. It can still be lent and put aside for a hold. 0 shows a returned copy on the shelf at once.",
  "settings.reshelving.save": "Save hours",

  // ── In app reminders, and whether a channel is working ──────────────────
  //
  // The one channel that needs nothing obtained first, and the standing record
  // of what each of them last did. Before this, a broken channel lived only in
  // the container log, which for a household is not a worse form of alerting
  // but the absence of one.
  "settings.inApp": "In the app",
  "settings.inAppEnable": "Show overdue loans in the app",
  "settings.inAppHint":
    "A note on the library page, and the overdue loans page it links to. Switched off, that page stays empty and every other channel keeps running. This is the only channel that needs nothing set up, so it is on to begin with.",
  "settings.inAppPrivacyNote":
    "This one has a reader, so the rule above does not apply to it: each person sees the overdue loans they lent or borrowed, including their own private books, and never anybody else's. In library mode each person sees every overdue loan in the library instead, and still never a private book somebody else added.",
  "settings.senderHealthNotYet":
    "Not run yet. These go out on the hour, and only when there is something to send.",
  "settings.senderHealthWorking": "Working. Last run on {when}.",
  "settings.senderHealthFailedOnce":
    "The last attempt failed: {detail} It will be tried again.",
  // No count in it. The refusal arm reports a channel as broken on its first
  // failure, so "1 attempts have failed in a row" was reachable and this
  // catalogue has no plural forms. What replaces it says more: when the run of
  // failures started, and when it was last tried, which is what tells a reader
  // whether the verdict is fresh.
  "settings.senderHealthBroken":
    "Not working since {since}. The last attempt was on {when}: {detail}",

  // ── Mail and chat reminders ─────────────────────────────────────────────
  //
  // The two channels a household has without building anything: a mailbox and
  // a group chat. The webhook is the third and stays where it was.
  "settings.senders": "Mail and chat reminders",
  "settings.sendersHint":
    "The same reminder, on channels a household already has. Each one is switched on by itself, and every one that is on gets the same message.",
  "settings.sendersPrivacyNote":
    "Both of these go to a mailbox or a chat that more than one person reads, so private books are left out of them exactly as they are left out of the webhook.",

  "settings.mail": "Email",
  "settings.mailEnable": "Send the reminder by email",
  "settings.mailHint":
    "One message to the household's own mailbox, listing the same loans.",
  "settings.mailServer": "Mail server",
  "settings.mailServerPlaceholder": "smtp.example.org",
  "settings.mailPort": "Port",
  "settings.mailUsername": "Mail username",
  "settings.mailUsernamePlaceholder":
    "Leave empty if the server needs no login",
  "settings.mailPassword": "Mail password",
  "settings.mailPasswordPlaceholder":
    "Paste a new password to replace the stored one",
  "settings.mailPasswordShow": "Show the mail password",
  "settings.mailPasswordHide": "Hide the mail password",
  "settings.mailPasswordSet": "A password is stored ({preview}).",
  "settings.mailPasswordMissing": "No password stored.",
  "settings.mailPasswordSave": "Save password",
  "settings.mailPasswordClear": "Remove stored password",
  "settings.mailSecurity": "Encryption",
  "settings.mailSecurityStartTls": "STARTTLS",
  "settings.mailSecurityTls": "TLS",
  "settings.mailSecurityNone": "None",
  "settings.mailSecurityHint":
    "Certificates and host names are always checked, and nothing here can switch that off. A password with no encryption is refused, because it would cross the network in the clear.",
  "settings.mailFrom": "From address",
  "settings.mailFromPlaceholder": "library@example.org",
  "settings.mailTo": "Send reminders to",
  "settings.mailToPlaceholder": "house@example.org",
  "settings.mailToHint":
    "One address, or several separated by commas. At most ten.",
  "settings.mailSave": "Save mail settings",
  "settings.mailFromEnv":
    "This deployment sets {fields} in its environment, so those fields are fixed here.",

  "settings.telegram": "Telegram",
  "settings.telegramEnable": "Send the reminder to a Telegram chat",
  "settings.telegramHint":
    "One message to one chat, not to each person. A bot cannot write to somebody who has never written to it first, so per person delivery would fail silently for anyone who skipped that step.",
  "settings.telegramToken": "Bot token",
  "settings.telegramTokenPlaceholder":
    "Paste a new token to replace the stored one",
  "settings.telegramTokenShow": "Show the bot token",
  "settings.telegramTokenHide": "Hide the bot token",
  "settings.telegramTokenSet": "A token is stored ({preview}).",
  "settings.telegramTokenMissing":
    "No token stored. Create a bot with @BotFather and paste the token it gives you.",
  "settings.telegramTokenSave": "Save token",
  "settings.telegramTokenClear": "Remove stored token",
  "settings.telegramChat": "Chat id",
  "settings.telegramChatPlaceholder": "-1001234567890",
  "settings.telegramChatHint":
    "The number of the group the bot was added to, or an @name for a public channel.",
  "settings.telegramChatSave": "Save chat id",
  "settings.telegramFromEnv":
    "This deployment sets this in its environment, so it is fixed here.",

  "settings.goodreads": "Goodreads",
  "settings.goodreadsEnable": "Show Goodreads lookup links",
  "settings.goodreadsHint":
    "Adds a link next to each title that searches Goodreads.",
  "settings.openAccess.title": "Open access",
  "settings.openAccess.addressLabel": "Contact address for Unpaywall",
  "settings.openAccess.addressHint":
    "Unpaywall asks every caller for one, and it leaves this server with each lookup, whether a member starts it from a book page or a run over the library asks it. Use a role address rather than a person's. Empty means only Crossref is asked.",
  "settings.openAccess.addressSave": "Save address",
  "settings.linkResolver.title": "Library link resolver",
  "settings.linkResolver.addressLabel": "Link resolver address (OpenURL)",
  "settings.linkResolver.addressHint":
    'Every book page then links to it as "Find it at my library", carrying the book\'s title, ISBN and DOI. An http or https address. Empty means no such link.',
  "settings.linkResolver.addressSave": "Save address",
  "settings.openAccessRun.title": "Free online copies for the whole library",
  "settings.openAccessRun.hint":
    "Asks Crossref, then Unpaywall, about every held book you can see that has an ISBN and no DOI, one book a second. It runs on the server while you do other things. A server restart ends it and drops its offers, and it is started again here.",
  "settings.openAccessRun.start": "Start a run",
  "settings.openAccessRun.stop": "Stop the run",
  "settings.openAccessRun.state.running": "Running",
  "settings.openAccessRun.state.stopping": "Stopping",
  "settings.openAccessRun.state.finished": "Finished",
  "settings.openAccessRun.state.stopped": "Stopped",
  "settings.openAccessRun.state.failed": "Ended early",
  "settings.openAccessRun.progress":
    "{done} of {total} books asked, {failed} refused by a service.",
  "settings.openAccessRun.none": "No offers to review.",
  "settings.openAccessRun.keepDoi": "Keep DOIs",
  "settings.openAccessRun.keepLink": "Keep links",
  "settings.openAccessRun.keep": "Keep",
  "settings.openAccessRun.keepSelected": "Keep the selected",
  "settings.openAccessRun.selectAll": "Select every offer",
  "settings.openAccessRun.select": "Select {title}",
  "settings.openAccessRun.noCopy": "No free copy known",
  "settings.openAccessRun.accepted": "{kept} kept, {notKept} not kept.",
  "settings.openAccessRun.failed": "The run could not be started or changed.",

  // ── Rating and reading dates ────────────────────────────────────────────
  "rating.label": "Your rating",
  "rating.clear": "Clear rating",
  "rating.setTo": "Rate {stars} out of 5",
  "rating.unrated": "Not rated",
  "rating.averageLabel": "Average rating",

  "reading.started": "Started {date}",
  "reading.finished": "Finished {date}",
  "reading.finishedThisYear": "Finished this year",

  // ── Reading progress ────────────────────────────────────────────────────
  //
  // Two units, and the strings say which one each number is in. A bare "64"
  // beside a bare "40" is two different claims that look like one.
  "progress.label": "Reading progress",
  "progress.none": "Nothing recorded yet.",
  "progress.onPage": "Page {page}",
  "progress.onPageOf": "Page {page} of {total}",
  "progress.atPercent": "{percent}% through",
  "progress.unit": "Record a page or a percentage",
  "progress.unitPage": "Page",
  "progress.unitPercent": "Percent",
  "progress.pagePlaceholder": "Page reached",
  "progress.percentPlaceholder": "Percent read",
  "progress.minutes": "Minutes read",
  "progress.minutesPlaceholder": "Minutes",
  "progress.minutesRead": "{minutes} min",
  "progress.record": "Record progress",
  "progress.removeEntry": "Remove this entry",

  // ── Series ──────────────────────────────────────────────────────────────
  "series.label": "Series",
  "series.title": "Series",
  "series.placeholder": "Series name",
  "series.numberPlaceholder": "No.",
  "series.partOf": "{name}, book {index}",
  "series.partOfUnnumbered": "Part of {name}",
  "series.bookCount": "{count} books",
  "series.missing": "Missing: {numbers}",
  "series.complete": "No gaps",
  "series.none": "No series yet",
  "series.noneHint": "Add a series to a book and it will show up here",
  "series.viewAll": "See the whole series",
  "series.couldNotLoad": "Could not load the series.",

  // ── Location ────────────────────────────────────────────────────────────
  "location.label": "Where it is",
  "location.placeholder": "Living room shelf 3",
  "location.unset": "Not recorded",
  "location.filterAll": "Anywhere",
  "location.hint": "Free text. Whatever you would say out loud.",
  "location.carriedOver":
    "Kept for the next book, so a whole shelf is typed once.",
  "location.batchLabel": "Shelf for everything in this run",

  // ── Carried from the last book ─────────────────────────────────────────
  "carry.heading": "Carried over from the last book",
  "carry.hint":
    "Each starts as the last book you added. Change or clear any of them for this one.",
  "carry.privateNotice":
    "This book starts private because the last one you added was. Nobody else will see it.",
  "carry.makePublic": "Make it visible to everyone",
  "carry.clearDate": "Clear",

  // ── Collections ─────────────────────────────────────────────────────────
  "collections.title": "Collections",
  "collections.label": "Collection",
  "collections.none": "Not in a collection",
  "collections.filterAll": "Any collection",
  "collections.filterUnfiled": "Not in a collection",
  "collections.bookCount": "{count} books",
  "collections.empty": "No collections yet",
  "collections.emptyHint":
    "A collection splits the shelf: physical from ebook, kept from sold, yours from mine. A book is in one collection, so pick the split that matters most and use tags for the rest.",
  "collections.explain":
    "A collection groups books. It never hides them: who can see a book is still up to whether it is private. A collection itself is listed for you when it holds a book you can see, when it holds a deleted book you can still find in the trash, or when it holds nothing at all.",
  "collections.newName": "Name",
  "collections.newPlaceholder": "Ebooks",
  "collections.create": "Add collection",
  "collections.creating": "Adding...",
  "collections.rename": "Rename",
  "collections.renamePrompt": "What should this collection be called?",
  "collections.prefix": "Call number prefix",
  "collections.prefixPrompt":
    "Which prefix should every call number on this shelf start with? Leave it empty for none.",
  "collections.prefixShown": "Call numbers start with {prefix}",
  "collections.delete": "Delete",
  "collections.deleteConfirm":
    'Delete "{name}"? The {count} books in it stay in the library, with no collection.',
  "collections.deleteRestrictedConfirm":
    'Delete "{name}"? The {count} books in it stay in the library, with no collection, and every member can then see those that are not private.',
  "collections.browse": "Show these books",
  "collections.reserved": "Not for loan",
  "collections.markReserved": "Mark not for loan",
  "collections.markOpen": "Lend as usual",
  "collections.restricted": "Admins only",
  "collections.markRestricted": "Mark admins only",
  "collections.markUnrestricted": "Show to every member",
  "collections.approval": "Lent with an admin's approval",
  "collections.readingRoom": "Reading room: lent for the day",
  "collections.markApproval": "Lend with an admin's approval",
  "collections.markReadingRoom": "Lend in the reading room only",
  "collections.unrestrictConfirm":
    'Show "{name}" to every member? Every copy on it that is not private becomes visible to them.',
  "collections.couldNotLoad": "Could not load the collections.",
  "collections.saving": "Filing...",
  "collections.movesTo":
    "Copies move to {name} {count} days after they were added",
  "collections.movesToHidden": "another collection",
  "collections.setMoves": "Move copies on by themselves",
  "collections.stopMoves": "Stop moving copies on",
  "collections.movesAfterDays": "Days after adding",
  "collections.movesToCollection": "Move to",
  "collections.refusedMovesToItself":
    "A collection cannot move its copies to itself.",
  "collections.refusedMovesToRestricted":
    "Copies cannot move by themselves to a collection only admins see.",
  "collections.refusedMovesInALoop":
    "That collection's copies move back here, so the same copies would go round for ever.",
  "collections.refusedMovedTo":
    "Another collection's copies move to this one. Stop that move first.",
  "collections.refusedMovesFromRestricted":
    "Copies cannot move by themselves out of a collection only admins see.",
  "collections.refusedMovesOn":
    "This collection's copies move on by themselves. Stop that move first.",

  // ── Patrons ─────────────────────────────────────────────────────────────
  // A library's word for the people who borrow from it. Never "customer" or
  // "user": a reader in a library would notice.
  "patrons.title": "Patrons",
  "patrons.explain":
    "The people who borrow from this library without an account in it. Members find and register them here at the desk; only an admin changes one.",
  "patrons.search": "Search patrons",
  "patrons.searchPlaceholder": "Name, email or card number",
  "patrons.searchHint":
    "Search by name, email or card number to find a patron.",
  "patrons.noMatch": "No patron matches that search.",
  "patrons.contactNotice.sent":
    "{name} was mailed which contact details changed, never the new details.",
  "patrons.contactNotice.noMail":
    "Saved. No notice went to {name}: mail is not set up.",
  "patrons.contactNotice.noAddress":
    "Saved. No notice went to {name}: the record has no email address.",
  "patrons.capped":
    "Showing the first {count}. A narrower search finds the rest.",
  "patrons.couldNotLoad": "Could not search the patrons.",
  "patrons.couldNotSave": "Could not save the patron.",
  "patrons.couldNotDelete": "Could not delete the patron.",
  "patrons.new": "New patron",
  "patrons.newTitle": "Register a patron",
  "patrons.editTitle": "Edit {name}",
  "patrons.register": "Register",
  "patrons.registering": "Registering...",
  "patrons.surname": "Surname",
  "patrons.givenNames": "Given names",
  "patrons.preferredName": "Preferred name",
  "patrons.preferredNameHint":
    "The name the patron asks to be called by. Cards and notices keep the registered name.",
  "patrons.extraFields": "Other details",
  "patrons.extraFieldValue": "{name}: {value}",
  "patrons.refused.fieldUnavailable":
    "One of the other details no longer exists. Close the form and open it again.",
  "patrons.refused.possibleDuplicate":
    "This patron may already be registered. Search the register first, or register again to register anyway.",
  "patrons.cardNumber": "Card number",
  "patrons.cardNumberHint":
    "Letters and digits, joined by at most a full stop, a slash or a hyphen. Letters are saved as capitals.",
  "patrons.cardNumberIssuedHint":
    "Leave it empty and a number is issued. A card from another system: letters and digits, joined by at most a full stop, a slash or a hyphen.",
  // A typed card number a scanner would read as a copy or a book (owner Q62).
  "patrons.refused.cardCopyShaped":
    "This card number reads like a copy's number or an ISBN, so a scanner would take it for a book. Choose another.",
  "patrons.contact": "Contact",
  "patrons.email": "Email",
  "patrons.phone": "Phone",
  "patrons.address": "Address",
  "patrons.street": "Street",
  "patrons.houseNumber": "House number",
  "patrons.postcode": "Postcode",
  "patrons.city": "City",
  "patrons.forgetsReturnedLoans": "Forgets returned loans",
  "patrons.forgetsReturnedLoansHint":
    "Each loan loses this patron when it comes back; loans already back lose them on saving. The patron can set this on their own card too.",
  "patrons.mails.heading": "Courtesy mails",
  "patrons.mails.pickup": "A copy put aside is ready, and lapses soon",
  "patrons.mails.dueSoon": "A loan is due soon",
  "patrons.mails.expiry": "The registration ends soon",
  "patrons.mails.autoRenewal":
    "Renew loans by themselves where their category's terms do",
  "patrons.expiresOn": "Registered until",
  // The patron's fee terms, drawn only in library mode. The category is an
  // admin's word and never reaches the patron.
  "patrons.fees": "Fees",
  "patrons.category": "Category",
  "patrons.noCategory": "No category",
  "patrons.feeExempt": "No fees",
  "patrons.feeExemptHint":
    "No overdue fee is charged to this patron, whatever the rules say.",
  "patrons.refused.categoryUnavailable":
    "This category is retired or no longer exists. Choose another.",
  "patrons.card": "Card {number}",
  "patrons.expiredOn": "Registration expired on {date}",
  "patrons.validUntil": "Registered until {date}",
  "patrons.noExpiry": "No expiry date",
  // The batch edit of the patrons selected (ticket 882). No plural engine, so
  // each count rides after a colon or in brackets.
  "patrons.batch.open": "Change category or expiry",
  "patrons.batch.title": "Change the selected patrons ({count})",
  "patrons.batch.explain":
    "Each change applies to every patron selected. A field left as it is changes nothing.",
  "patrons.batch.keep": "Leave as it is",
  "patrons.batch.setExpiry": "Set a new date",
  "patrons.batch.newExpiry": "New expiry date",
  "patrons.batch.apply": "Apply",
  "patrons.batch.applying": "Applying...",
  "patrons.batch.couldNotApply": "Could not change the patrons.",
  "patrons.batch.done":
    "Changed: {updated}. Already so: {unchanged}. No longer registered: {skipped}.",
  // Importing another system's patrons (ticket 862): a row refused is listed
  // by its spreadsheet row, the header being row 1, and the rest imports.
  "patrons.import.open": "Import patrons",
  "patrons.import.title": "Import patrons from another system",
  "patrons.import.explain":
    "A CSV file with a header row and a surname column, such as a Koha patron export. A row whose card number is already in use, or which the registration form would refuse, is listed here and the rest are imported. A row with no card number is issued one, so the same file sent again imports that row again. The import sends no mail and opens no account.",
  // The category codes of the file chosen (Q417), mapped before the import.
  "patrons.import.codes.title": "Category codes in this file",
  "patrons.import.codes.explain":
    "Pick the category each code's rows are given. A code that is the name of a category here is picked already; Koha's codes, such as PT or J, usually are not. A code left as not imported refuses its rows, which are listed after the import. A row with no code imports with no category.",
  "patrons.import.codes.code": "Code",
  "patrons.import.codes.rows": "Rows",
  "patrons.import.codes.categoryFor": "Category for {code}",
  "patrons.import.codes.notImported": "Not imported",
  "patrons.import.file": "CSV file",
  "patrons.import.start": "Import",
  "patrons.import.importing": "Importing...",
  "patrons.import.couldNot": "Could not import the file.",
  "patrons.import.done":
    "Imported: {imported}. Card numbers issued: {issued}. Refused: {refused}.",
  "patrons.import.row": "Row",
  "patrons.import.reason": "Why",
  "patrons.import.reason.invalid": "The form would refuse it: {fields}",
  "patrons.import.reason.taken": "Another patron carries this card number",
  "patrons.import.reason.withdrawn":
    "This card number belonged to a replaced card",
  "patrons.import.reason.copyShaped": "Reads as a copy's number or an ISBN",
  "patrons.import.reason.repeated": "An earlier row carries this card number",
  "patrons.import.reason.unmappedCategory":
    "No category was picked for its code {code}: pick one and send the file again",
  "patrons.import.duplicates":
    "Imported, but may repeat a patron already registered, or an earlier row, by the same name or email address: rows {rows}.",
  "patrons.import.ignored": "Columns not read: {columns}.",
  "patrons.import.refused.empty": "That file is empty.",
  "patrons.import.refused.noTable": "That file could not be read as a table.",
  "patrons.import.refused.noSurname":
    "That file has no surname column, so no patron in it can be registered.",
  "patrons.import.refused.tooManyRows":
    "One import takes at most {count} patrons, and that file holds more. Split it and import each part.",
  "patrons.import.refused.tooLarge":
    "That file is too large to import. Split it and import each part.",
  // A member at the desk (Q138): the name, the whole card or its last four,
  // never an email or a card prefix, and a row shows the card's tail alone.
  "patrons.desk.explain":
    "Find the patron at the desk by name, by the whole card number or by its last four characters.",
  "patrons.desk.searchPlaceholder": "Name or card number",
  "patrons.desk.searchHint":
    "Search by name, by the whole card number or by its last four characters.",
  "patrons.desk.more":
    "More patrons match than are shown. A narrower search finds them.",
  "patrons.desk.cardTail": "Card ending {digits}",
  "patrons.cardFeeDue": "Card fee due",
  // Says it cannot be undone, what survives (the loan dates) and what a desk
  // loses that it may not expect: who holds a book still out with them.
  "patrons.deleteConfirm":
    "Delete {name}? Their record is erased, and that cannot be undone. Their loans keep the dates each book went out and came back, and no longer name them. A book still out with them stays recorded as out, with no borrower.",

  // ── Library cards ───────────────────────────────────────────────────────
  // Printed on the server; the dialog names each patron who gets no card and
  // why. No plural engine, so each count rides after a colon or in brackets.
  "cards.title": "Print library cards",
  "cards.print": "Print card",
  "cards.select": "Select {name}",
  "cards.selected": "Selected: {count}",
  "cards.printSelected": "Print their cards",
  "cards.clearSelection": "Clear the selection",
  "cards.planning": "Laying out the cards...",
  "cards.summary": "Cards to print: {count}. Sheets: {pages}.",
  "cards.skipped": "No longer registered: {count}.",
  "cards.refusedTitle": "No card for these ({count})",
  // The layout cannot tell a long name from a small sheet, so it blames neither.
  "cards.refusal.doesNotFit": "Does not fit a card on this sheet",
  "cards.refusal.cannotDraw":
    "Name holds characters the card font cannot print",
  "cards.planFailed": "The cards could not be laid out.",
  "cards.stock": "Card sheet",
  "cards.startAt": "Start at card",
  "cards.startAtOutOfRange": "This sheet holds cards 1 to {count}.",
  "cards.sheetsFailed": "The card sheets could not be loaded.",
  "cards.noLibraryName": "A card carries the library's name, and none is set.",
  "cards.setLibraryName": "Set the library name",
  // Printed before the registration's end date, while the library prints it.
  "cards.validUntil": "Valid until",
  "cards.replace": "Replace lost card",
  // Says it cannot be undone and what stays: the loans name the patron, not
  // the number.
  "cards.replaceConfirm":
    "Replace the card of {name}? Card {number} stops lending at once and for good, and a new number is issued. Their loans and requests stay.",
  "cards.couldNotReplace": "Could not replace the card.",
  "cards.registered": "{name} is registered, with card {number}.",
  "cards.replaced":
    "{name} has a new card, {number}. The old card no longer lends: keep it if it is handed in.",
  "cards.printNow": "Print the card",
  "cards.notNow": "Not now",

  // ── A patron's own account, at the desk ─────────────────────────────────
  // The desk invites; the patron chooses a username and a password from a
  // code. The desk never sees a password, and sees a code only on a slip.
  "patronAccount.title": "Account",
  "patronAccount.none": "No account",
  "patronAccount.invitedByMail": "Invited until {date}, by mail",
  "patronAccount.invitedBySlip": "Invited until {date}, by slip",
  "patronAccount.holds": "Account {username}",
  "patronAccount.lastSignIn": "last signed in {date}",
  "patronAccount.neverSignedIn": "not signed in yet",
  "patronAccount.inviteByMail": "Invite by mail",
  "patronAccount.printSlip": "Print an invite slip",
  "patronAccount.close": "Close account",
  "patronAccount.withdraw": "Withdraw the invite",
  "patronAccount.closeConfirm":
    "Close the account of {name}? They can no longer sign in. The patron and their loans stay, and the desk can invite them again.",
  "patronAccount.withdrawConfirm":
    "Withdraw the invite to {name}? The code they hold stops working.",
  "patronAccount.mailed":
    "The invite is on its way. The code is in the patron's mailbox alone.",
  "patronAccount.couldNotInvite": "Could not invite the patron.",
  "patronAccount.couldNotClose": "Could not close the account.",
  "patronAccount.resetByMail": "Send a reset by mail",
  "patronAccount.printResetSlip": "Print a reset slip",
  "patronAccount.resetMailed":
    "The reset is on its way. The code is in the patron's mailbox alone.",
  "patronAccount.couldNotReset": "Could not send the reset.",
  "patronAccount.notOffered":
    "Patron accounts need library mode, a secure (https) address and this app's own sign in.",

  // ── Who answers for a patron, at the register (ticket 885) ──────────────
  "patronGuarantor.title": "Guarantor",
  "patronGuarantor.by": "Answered for by {name}",
  "patronGuarantor.answersFor": "Answers for {names}",
  "patronGuarantor.none": "No guarantor",
  "patronGuarantor.name": "Name a guarantor",
  "patronGuarantor.card": "The guarantor's card number",
  "patronGuarantor.clear": "Remove the guarantor",
  "patronGuarantor.clearConfirm":
    "Remove {name} as guarantor of {patron}? Notices then go to {patron} again.",
  "patronGuarantor.couldNotSet": "Could not name the guarantor.",
  "patronGuarantor.couldNotClear": "Could not remove the guarantor.",
  "patronGuarantor.refused.unknown": "No patron carries this card number.",
  "patronGuarantor.refused.own": "A patron cannot answer for themselves.",
  "patronGuarantor.refused.hasGuarantor":
    "This card's patron has a guarantor of their own and cannot be one.",
  "patronGuarantor.refused.guaranteesOthers":
    "This patron answers for others and cannot have a guarantor.",
  "patronGuarantor.refused.withdrawn":
    "This card was replaced: ask for the current one.",

  // ── A patron's fees, at the desk ────────────────────────────────────────
  // Taking money is a desk gesture; waiving, charging by hand and voiding are
  // judgements, offered only in an admin's own session.
  "patronFees.title": "Fees",
  "patronFees.show": "Show fees",
  "patronFees.hide": "Hide fees",
  "patronFees.couldNotLoad": "Could not load the fees.",
  "patronFees.notInUse": "Fees are not in use.",
  "patronFees.owed": "Owed: {amount}",
  "patronFees.nothingOwed": "Nothing owed",
  "patronGuaranteed.title": "Those you answer for",
  "patronGuaranteed.nothing": "Nothing out and nothing owed.",
  "patronGuaranteed.fee": "{what}: {amount} left",
  "patronFees.overdue": "Late return of {title}",
  "patronFees.overdueUntitled": "Late return",
  "patronFees.withheldTitle": "a copy not shown to you",
  "patronFees.days": "Days late: {late}, charged: {charged}",
  "patronFees.left": "{owed} of {amount} left",
  "patronFees.takePayment": "Take payment",
  "patronFees.waive": "Waive",
  "patronFees.addCharge": "Add a charge",
  "patronFees.receipts": "Receipts",
  "patronFees.receiptLine": "No. {id}, {date}: {total}, {method}",
  // At a Lectern, for a receipt that paid a fee touched by a refund, whose
  // total would show the refund (ticket 844).
  "patronFees.receiptLineAtLectern": "No. {id}, {date}: {method}",
  "patronFees.voided": "voided",
  "patronFees.print": "Print",
  "patronFees.void": "Void",
  "patronFees.method.cash": "Cash",
  "patronFees.method.card": "Card",
  "patronFees.method.transfer": "Bank transfer",
  "patronFees.method.other": "Other",
  "patronFees.payTitle": "Take a payment from {name}",
  "patronFees.amount": "Amount ({currency})",
  "patronFees.paidBy": "Paid by",
  "patronFees.pay": "Pay",
  "patronFees.paying": "Paying…",
  "patronFees.badAmount":
    "An amount above zero is needed, with no more decimals than the currency has.",
  "patronFees.reason": "Reason",
  "patronFees.waiveTitle": "Waive a fee",
  "patronFees.waiveAmount":
    "Amount to waive ({currency}); empty waives all that is left",
  "patronFees.chargeTitle": "Add a charge for {name}",
  "patronFees.voidTitle": "Void receipt No. {id}",
  "patronFees.voidExplain": "What the receipt paid is owed again.",
  "patronFees.saving": "Saving…",
  "patronFees.couldNotPay": "Could not take the payment.",
  "patronFees.couldNotSave": "Could not save.",
  "patronFees.dueBack": "{amount} due back",
  // On My card, at home and at a Lectern alike; the figure stays on its fee
  // line at home and never reaches a Lectern's public screen (ticket 844).
  "patronFees.refundDue": "A refund is due to you. Please see the desk.",
  "patronFees.giveRefund": "Give refund",
  "patronFees.refunds": "Refunds",
  "patronFees.refundLine": "{date}: {amount} given back, {method}",
  "patronFees.refundLineAtLectern": "{date}: a refund given, {method}",
  "patronFees.refundTitle": "Give a refund to {name}",
  "patronFees.refundedAs": "Given back as",
  "patronFees.refunding": "Giving back…",
  "patronFees.couldNotRefund": "Could not give the refund.",
  "patronFees.voidRefundTitle": "Void a refund",
  "patronFees.voidRefundExplain":
    "What the refund gave back is due back again.",
  // Worded by the refusal's code, so a German desk does not read the
  // server's English sentence.
  "patronFees.refused.overpaid": "That is more than is owed.",
  "patronFees.refused.overwaived": "That is more than is left of this fee.",
  "patronFees.refused.feeSettled": "Nothing is left of this fee.",
  "patronFees.refused.feesNotInForce": "Fees are not switched on.",
  "patronFees.refused.receiptVoided": "This receipt is voided already.",
  "patronFees.refused.anonymised": "This no longer names a patron.",
  "patronFees.refused.mixedCurrencies":
    "These fees are in more than one currency. Take each currency separately.",
  "patronFees.refused.feeNotOwed":
    "One of these fees is no longer owed. Close this and look at the bill again.",
  "patronFees.refused.requestKeyTaken":
    "This payment could not be matched. Close this and take it again.",
  "patronFees.refused.overRefund": "That is more than is due back.",
  "patronFees.refused.notRefundable": "This fee is not this patron's.",
  "patronFees.refused.refundVoided": "This refund is voided already.",
  "patronFees.refused.refunded":
    "A refund gave back what this receipt paid. Void the refund first.",
  // The receipt the patron takes home. What prints is the receipt alone.
  "patronReceipt.dialogTitle": "Receipt",
  "patronReceipt.number": "Receipt No. {id}",
  "patronReceipt.taken": "{date}, taken by {user}",
  "patronReceipt.patron": "{name}, card {card}",
  "patronReceipt.due": "Due {date}",
  "patronReceipt.returned": "returned {date}",
  "patronReceipt.lost": "lost {date}",
  "patronReceipt.withheldTitle": "a copy not shown here",
  "patronFees.handCharge": "Charge: {reason}",
  "patronFees.manual": "Charge by hand",
  "patronFees.cardFee": "Yearly card fee",
  "patronFees.replacement": "Replacement of a lost copy",
  "patronFees.processing": "Processing of a lost copy",
  "patronFees.replacementOf": "Replacement of {title}",
  "patronFees.processingOf": "Processing of {title}",
  "patronReceipt.total": "Total",
  "patronReceipt.method": "Paid by: {method}",
  "patronReceipt.voided": "Voided on {date}",
  "patronReceipt.print": "Print",
  // Paying for another patron at the desk (Q160 to Q162). The view faces the
  // person paying, so it holds the total and nothing that names a loan.
  "payForAnother.open": "Pay for this patron",
  "payForAnother.title": "Pay for this patron",
  "payForAnother.explain":
    "Shown to the person paying: the total alone, with no titles, dates or card.",
  "payForAnother.lateItems": "Late items: {count}",
  "payForAnother.named": "The person paying asks to be named",
  "payForAnother.payerName": "Name of the person paying",
  "payForAnother.nameNeeded": "A name is needed, or untick the box.",
  "payForAnother.back": "Back to the record",
  "payForAnother.paidFor": "Paid for {payee}",
  "payForAnother.from": "From {payer}",
  // On the patron's own card and the staff record: the day, the amount, and
  // the payer only where they agreed to be named.
  "paidByOthers.title": "Paid by others at the desk",
  "paidByOthers.line": "{date}: {amount} paid at the desk by another person",
  "paidByOthers.lineNamed": "{date}: {amount} paid at the desk by {payer}",
  // The slip the desk prints and hands over. It names no library: there is
  // no library name setting yet.
  "patronSlip.dialogTitle": "Invite slip",
  "patronSlip.showsOnce":
    "This code is shown once. Print the slip now: closing this window loses it, and a new slip ends this code.",
  "patronSlip.print": "Print",
  "patronSlip.heading": "Your library account",
  "patronSlip.explain":
    "With this code you choose a username and a password of your own.",
  "patronSlip.code": "Your code",
  "patronSlip.validUntil": "Valid until {date}, once.",
  "patronSlip.goTo": "Enter it at this address:",
  "patronSlip.askTheDesk": "Ask at the desk where to enter it.",
  "patronSlip.resetDialogTitle": "Reset slip",
  "patronSlip.resetHeading": "Your library password",
  "patronSlip.resetExplain":
    "With this code you set a new password for your account.",

  // ── Joining: a patron redeems their invite ──────────────────────────────
  "patronJoin.title": "Open your library account",
  "patronJoin.explain":
    "Enter the code from your invite, then choose a username and a password.",
  "patronJoin.code": "Invite code",
  "patronJoin.username": "Username",
  "patronJoin.usernameHint":
    "3 to 32 letters or digits, with a full stop, an underscore or a hyphen between them. It cannot be changed later.",
  "patronJoin.password": "Password",
  "patronJoin.passwordHint":
    "At least {count} characters. Not a common password, your username or your card number.",
  "patronJoin.passwordAgain": "Password again",
  "patronJoin.mismatch": "The two passwords differ.",
  "patronJoin.submit": "Open account",
  "patronJoin.submitting": "Opening...",
  "patronJoin.done": "Your account {username} is open.",
  "patronJoin.badCode":
    "This code does not open an account. It may have expired or been used already; ask at the desk for a new one.",
  "patronJoin.taken": "That username is taken. Choose another.",
  "patronJoin.tooCommon":
    "That password is one of the most common. Choose another.",
  "patronJoin.isUsername": "The password may not be your username.",
  "patronJoin.isCardNumber": "The password may not be your card number.",
  "patronJoin.notOffered": "This library does not offer patron accounts.",
  "patronJoin.couldNotJoin": "Could not open the account.",

  // ── A patron's own page at home ─────────────────────────────────────────
  // One sentence for every refused sign in, as the server gives one answer.
  "patron.title": "Your library account",
  "patron.explain":
    "Sign in with the username and password you chose when you opened your account.",
  "patron.username": "Username",
  "patron.password": "Password",
  "patron.signIn": "Sign in",
  "patron.signingIn": "Signing in...",
  "patron.forgot": "Forgot your password?",
  "patron.notRecognised": "Username or password not recognised.",
  "patron.tooMany": "Too many attempts. Try again later, or ask at the desk.",
  "patron.notOffered": "This library does not offer patron accounts.",
  "patron.locked":
    "This account was locked after a long time unused. Please ask at the desk.",
  "patron.couldNotSignIn": "Could not sign in.",
  "patron.hello": "Hello, {name}",
  "patron.helloNoName": "Hello",
  "patron.passwordSetInvite":
    "Password chosen when the account was opened, on {date}.",
  "patron.passwordSetMail": "Password set by a reset mail on {date}.",
  "patron.passwordSetDesk": "Password set at the desk on {date}.",
  "patron.passwordSetSelf": "Password changed on {date}.",
  "patron.validUntil": "Card valid until {date}.",
  "patron.couldNotLoad": "Could not load the account.",
  "patron.recordName": "Name on the record: {name}",
  "patron.cardEnding": "Card ending {digits}",

  // ── A patron's card on their phone and due dates feed, at home only ─────
  "patron.libraryCard.title": "Library card",
  "patron.libraryCard.hint": "Show this at the desk in place of the card.",
  "patron.libraryCard.bars": "Barcode of card number {number}",
  "patron.libraryCard.couldNotLoad": "Could not load the library card.",
  "patron.dueFeed.title": "Due dates in a calendar",
  "patron.dueFeed.explain":
    "A private address a calendar app can subscribe to, with the due date of each loan.",
  "patron.dueFeed.make": "Make an address",
  "patron.dueFeed.address": "Calendar address",
  "patron.dueFeed.private":
    "This address is shown once. Keep it private: whoever has it sees the titles on loan, and so does the calendar service it is given to.",
  "patron.dueFeed.paste":
    "Paste this address, starting https, where your calendar app subscribes to a calendar by address.",
  "patron.dueFeed.copy": "Copy the address",
  "patron.dueFeed.copied": "Copied.",
  "patron.dueFeed.subscribe": "Open in a calendar app",
  "patron.dueFeed.on": "A calendar address is in use.",
  "patron.dueFeed.renewHint":
    "A new address stops the one before; Stop ends it without a new one.",
  "patron.dueFeed.renew": "Make a new address",
  "patron.dueFeed.stop": "Stop",
  "patron.dueFeed.couldNotLoad": "Could not load the calendar address.",
  "patron.dueFeed.couldNotChange": "Could not change it. Please try again.",

  // ── A patron's own contact details, at home only ────────────────────────
  "patron.contact.title": "Contact details",
  "patron.contact.email": "Email: {email}",
  "patron.contact.phone": "Phone",
  "patron.contact.street": "Street",
  "patron.contact.houseNumber": "House number",
  "patron.contact.postcode": "Postcode",
  "patron.contact.city": "City",
  "patron.contact.none": "none",
  "patron.contact.edit": "Change phone and address",
  "patron.contact.couldNotLoad": "Could not load the contact details.",
  "patron.contact.couldNotSave": "Could not save. Please try again.",
  "patron.contact.emailAtDesk":
    "The library cannot send mail, so the desk changes the email address.",
  "patron.contact.newEmail": "New email address",
  "patron.contact.password": "Current password",
  "patron.contact.sendCode": "Send a code",
  "patron.contact.waiting":
    "A code was sent to {email}. The address changes once the code is entered.",
  "patron.contact.code": "Code",
  "patron.contact.confirm": "Confirm",
  "patron.contact.wrongPassword": "The current password is not right.",
  "patron.contact.addressRefused":
    "The library's mail server does not take that address.",
  "patron.contact.wrongCode":
    "That code does not confirm an address. Ask for a new one.",
  "patron.contact.tooMany": "Too many attempts. Try again later.",
  "patron.idle": "This page signs out after {count} minutes without use.",
  "patron.signOut": "Sign out",
  "patron.signingOut": "Signing out...",

  // ── A patron's own fees ─────────────────────────────────────────────────
  // Effects only: never who took a payment or waived a fee, never a category.
  "patron.fees.couldNotLoad": "Could not load the fees.",
  "patron.fees.blocked":
    "There are fees to settle on your card. Please see the desk.",
  "patron.fees.manual": "A charge from the desk",
  "patron.fees.charged": "Charged on {date}: {amount}",
  // At a Lectern, on a fee with money due back: no figure (ticket 844).
  "patron.fees.chargedOn": "Charged on {date}",
  "patron.fees.paid": "{amount} paid",
  "patron.fees.waived": "{amount} waived",
  "patron.fees.left": "{amount} left",
  "patron.fees.settled": "Settled",
  "patron.fees.late": "Late, still out",
  "patron.fees.soFar": "Built up so far: {amount}",
  "patron.fees.soFarExplain":
    "The fee is charged when the item comes back or is renewed, and can grow until then.",

  // ── A patron's own loans ────────────────────────────────────────────────
  // What the card shows of a copy: its title and author, never where it stands.
  "patron.loans.title": "On loan",
  // Ticket 851: the block in force, with the message staff gave; never their reason.
  "patron.blocked.until": "You cannot borrow through {date}.",
  "patron.blocked.untilLifted":
    "You cannot borrow until the library lifts a block on your card.",
  "patron.blocked.overdue":
    "You cannot borrow while loans are overdue. Bring them back to borrow again.",
  "patron.blocked.message": "From the library: {message}",
  // The patron's own limits, each figure alone and never the category behind it.
  "patron.limits.both":
    "You may borrow up to {loans} and request up to {requests}.",
  "patron.limits.loans": "You may borrow up to {loans}.",
  "patron.limits.requests": "You may request up to {requests}.",
  "patron.loans.none": "Nothing on loan.",
  "patron.loans.couldNotLoad": "Could not load the loans.",
  "patron.loans.removed": "A removed item",
  "patron.loans.due": "Due {date}",
  "patron.loans.noDue": "No due date",
  "patron.loans.overdue": "Overdue",
  "patron.loans.renewalsLeft": "Renewals left: {count}",
  "patron.loans.renewableFrom": "You can renew this from {date}.",
  "patron.loans.atHardDueDate":
    "Due on the last day your loans may run, so it cannot be renewed.",
  "patron.loans.claimed": "You told us you returned this on {date}.",
  "patron.loans.renew": "Renew",
  "patron.loans.renewing": "Renewing...",
  "patron.loans.renewTitle": "Renew {title}",
  "patron.loans.refused.renewalsExhausted":
    "This loan has been renewed as often as the library allows.",
  "patron.loans.refused.tooSoon":
    "This loan cannot be renewed yet. Please try again closer to its due date.",
  "patron.loans.refused.readingRoom":
    "This was lent for the day in the reading room and is not renewed.",
  "patron.loans.refused.noLoanPeriod":
    "Loans here have no due date, so there is nothing to renew.",
  "patron.loans.refused.renewedJustNow": "This loan was renewed a moment ago.",
  "patron.loans.refused.claimedReturned":
    "This loan is reported as returned, so it cannot be renewed. Please ask at the desk.",
  "patron.loans.refused.feeBlocked":
    "There are fees to settle on your card. Please see the desk.",
  "patron.loans.refused.wanted":
    "Somebody is waiting for this title, so this loan cannot be renewed. Please bring it back by its due date.",
  "patron.loans.refused.gone":
    "This loan is no longer on the card. It may have come back.",
  "patron.loans.refused.other": "Could not renew. Please ask at the desk.",
  "patron.refused.title": "Not filed",
  "patron.refused.hint":
    "Requests made with your card at a Lectern in the library that could not be filed.",
  "patron.history.title": "Past loans",
  "patron.history.none": "Nothing returned yet.",
  "patron.history.forgotten":
    "Returned loans are forgotten when they come back.",
  "patron.history.dates": "Borrowed {loaned}, returned {returned}",
  // A loan declared lost closes at that instant (ticket 844), so it says lost
  // where a returned one says returned, never both.
  "patron.history.lost": "Borrowed {loaned}, lost {lost}",
  "patron.history.kept": "The library keeps returned loans for {count} days.",
  "patron.history.more": "The latest {shown} of {total}.",
  "patron.forget.label": "Forget my returned loans",
  "patron.forget.explain":
    "Each loan leaves this card when it comes back, and loans already back leave at once. The library still counts them, without a name.",
  "patron.forget.confirm":
    "Forget {count} returned loans now? Their names leave this card for good and cannot be brought back.",
  "patron.forget.couldNotSave": "Could not change this setting.",
  "patron.mails.heading": "Mail me",
  "patron.mails.pickup":
    "When a copy I asked for is ready, and before it goes back",
  "patron.mails.dueSoon": "A few days before a loan is due",
  "patron.mails.expiry": "Before my registration ends",
  "patron.mails.autoRenewal":
    "Renew my loans by themselves the day before they are due, and tell me what renewed",
  "patron.mails.explain":
    "Overdue reminders and mails about your account cannot be turned off here. The library decides whether each of these goes out at all.",
  "patron.mails.couldNotSave": "Could not change which mails you get.",
  // The titles a patron waits for: their own place as a number, nobody else's.
  "patron.waiting.title": "Waiting for",
  "patron.waiting.none": "Not waiting for anything.",
  "patron.waiting.couldNotLoad": "Could not load the waiting list.",
  "patron.waiting.position": "Number {position} in line",
  "patron.waiting.since": "Waiting since {date}",
  "patron.waiting.notWantedAfter": "Not wanted after {date}",
  "patron.waiting.suspendedUntil":
    "Paused until {date}. The place in line is kept.",
  "patron.waiting.changeDates": "Pause or set an end date",
  "patron.waiting.changeDatesFor": "Pause or set an end date for {title}",
  "patron.waiting.datesFor": "Dates for {title}",
  "patron.waiting.pauseUntil": "Paused until",
  "patron.waiting.wantedUntil": "Not wanted after",
  "patron.waiting.datesHint":
    "Leave a date empty for none. While paused, your place in line is kept and the copy goes to the next reader.",
  "patron.waiting.datePast": "The not wanted after date cannot be in the past.",
  "patron.waiting.pauseAfterEnd":
    "The pause cannot run past the not wanted after date.",
  "patron.waiting.pauseTooLong":
    "The pause is longer than the library allows. Choose an earlier day.",
  "patron.waiting.couldNotSave": "Could not save the dates. Please try again.",
  "patron.waiting.leave": "Leave the queue",
  "patron.waiting.leaveTitle": "Leave the queue for {title}",
  "patron.waiting.leaveAgain": "Tap again to leave",
  "patron.waiting.leaveSure": "Tap again to leave the queue for {title}",
  "patron.waiting.leaving": "Leaving...",
  "patron.waiting.couldNotLeave":
    "Could not leave the queue. Please try again.",
  "patron.list.title": "My list",
  "patron.list.none":
    "No titles on your list yet. Add one from its record in the catalogue.",
  "patron.list.couldNotLoad": "Could not load your list.",
  "patron.list.kept": "Kept since {date}",
  "patron.list.remove": "Remove",
  "patron.list.removeTitle": "Remove {title} from your list",
  "patron.list.removing": "Removing...",
  "patron.list.couldNotRemove": "Could not remove the title. Please try again.",
  "patron.suggestions.title": "Suggest a title",
  "patron.suggestions.titleField": "Title",
  "patron.suggestions.authorField": "Author",
  "patron.suggestions.noteField": "Note for the library",
  "patron.suggestions.send": "Suggest",
  "patron.suggestions.sent":
    "Thank you. The library will look at your suggestion.",
  "patron.suggestions.tooMany":
    "You have sent several suggestions this hour. Please try again later.",
  "patron.suggestions.couldNotSend":
    "Could not send the suggestion. Please try again.",
  "patron.suggestions.couldNotLoad": "Could not load your suggestions.",
  "patron.suggestions.sentOn": "Suggested on {date}.",
  "patron.suggestions.decidedOn": "Decided on {date}.",
  "patron.suggestions.stateSuggested": "Waiting for the library to decide.",
  "patron.suggestions.stateAccepted": "Accepted; the library will order it.",
  "patron.suggestions.stateOrdered": "Ordered.",
  "patron.suggestions.stateDeclined": "Declined.",

  // ââ A patron who forgot their password ââââââââââââââââââââââââââââââââââ
  // One answer to every request, as the server gives one whatever matched.
  "patronReset.title": "Set a new password",
  "patronReset.requestExplain":
    "Enter your username or the email address on your library record, and a code for a new password is mailed there.",
  "patronReset.name": "Username or email address",
  "patronReset.ask": "Send a code",
  "patronReset.asking": "Sending...",
  "patronReset.answer":
    "If an account matches, a code is on its way to its email address. No email on file? Ask at the desk.",
  "patronReset.haveCode": "I have a code",
  "patronReset.resetExplain":
    "Enter the code from your mail or from the desk's slip, then choose a new password.",
  "patronReset.code": "Reset code",
  "patronReset.password": "New password",
  "patronReset.set": "Set password",
  "patronReset.setting": "Setting...",
  "patronReset.done":
    "Your new password is set. Every device signed in to your account is signed out.",
  "patronReset.toSignIn": "Sign in",
  "patronReset.askForCode": "I need a code",
  "patronReset.backToSignIn": "Back to sign in",
  "patronReset.badCode":
    "This code does not set a password. It may have expired or been used already; ask for a new one.",
  "patronReset.tooMany":
    "Too many attempts. Try again later, or ask at the desk.",
  "patronReset.notOffered": "This library does not offer patron accounts.",
  "patronReset.couldNotAsk": "Could not send the request.",
  "patronReset.couldNotSet": "Could not set the password.",

  // ── Lending to a patron ─────────────────────────────────────────────────
  // The loan form's two doors to the register, and what a loan says of a
  // patron. An admin reads the patron's name and card on every loan, filled
  // per viewer by the server; every other reader is told "a registered patron"
  // and no more. The admin's patron record lists the books the patron has out.
  "loans.borrowerPatron": "A registered patron",
  "loans.patronExisting": "Existing patron",
  "loans.patronNew": "New patron",
  "loans.patronFindTitle": "Find a patron",
  "loans.patronChange": "Choose another",
  "loans.badgePatron": "Loaned to a registered patron",
  "loans.loanedToPatronBy": "Loaned to a registered patron by {by}",
  "loans.badgeNamedPatron": "Loaned to {name}, card {card}",
  "loans.loanedToNamedPatronBy": "Loaned to {name}, card {card}, by {by}",
  "patrons.openLoans": "Books out",
  "patrons.outSince": "Out since {date}",

  // ── The staff record (Q132, Q133) ───────────────────────────────────────
  "patronRecord.open": "Staff record",
  "patronRecord.openFor": "Open the staff record of {name}",
  "patronRecord.title": "Staff record: {name}",
  "patronRecord.couldNotLoad": "Could not load the record.",
  "patronRecord.category": "Category: {name}",
  "patronRecord.feeExempt": "Exempt from fees",
  "patronRecord.hasAccount": "Has an account of their own",
  "patronRecord.noAccount": "No account of their own",
  "patronRecord.nothingOut": "No books out",
  // Q132: the desk learns the patron has a copy out, never which.
  "patronRecord.unseenCopy": "A copy you cannot see",
  "patronRecord.due": "Due {date}",
  "patronRecord.changeDue": "Change due date",
  "patronRecord.newDue": "New due date",
  "patronRecord.dueRefused":
    "That date is before today or past the hard due date of the patron's category.",
  "patronRecord.couldNotChangeDue": "Could not change the due date.",
  "patronRecord.overdue": "Overdue",
  "patronRecord.refusedRequests": "Typed at a Lectern, not filed",
  "patronRecord.messages": "Mail sent to the patron",
  "patronRecord.messageLine": "{date} {time}: {what}",
  "patronRecord.messageKind.contactChanged": "Contact details changed",
  "patronRecord.messageKind.emailChanged": "Email address changed",
  "patronRecord.messageKind.emailCode": "Code for a new email address",
  "patronRecord.messageKind.typedRequest": "Request typed at a Lectern",
  "patronRecord.messageKind.overdueLetter": "Overdue notice by letter",
  "patronRecord.messagesMore":
    "Only the latest {count} mails are listed. More are kept.",
  "patronRecord.history": "Ended loans",
  "patronRecord.noHistory": "No ended loans are kept.",
  "patronRecord.returned": "Out {out}, back {back}",
  "patronRecord.lost": "Out {out}, lost {lost}",
  "patronRecord.historyMore":
    "Only the latest {count} ended loans are listed. More are kept.",
  "patronRecord.blocksLending":
    "Owes enough that no further loan is allowed until something is paid.",
  "patronRecord.feeLine": "{what}: {owed}",
  "patronRecord.export": "Export for an access request",
  "patronRecord.exporting": "Exporting...",
  "patronRecord.exportExplain":
    "Contact, account, sign ins, loans, fees, payments, requests, mail sent and staff notes, as one JSON file that also says what it leaves out and why.",
  "patronRecord.couldNotExport": "Could not export the record.",
  // Ticket 877: a registration no card fee is charged for, renewed for a year.
  "patronRecord.renew": "Renew for a year",
  "patronRecord.renewing": "Renewing...",
  "patronRecord.couldNotRenew": "Could not renew the registration.",
  "patronRecord.renewRefused.noExpiry":
    "This registration has no end to renew.",
  "patronRecord.renewRefused.cardFeeCharges":
    "This patron renews by paying the yearly card fee.",
  "patronRecord.renewRefused.cardFeeOpen":
    "This patron's card fee is charged and not yet settled. Paying it renews the registration.",
  "patronRecord.renewRefused.notDue":
    "This registration is renewed from 30 days before it ends.",
  "patronRecord.renewRefused.moved":
    "The registration end changed meanwhile. The record now shows the new one.",
  // Ticket 825 phase 8: the desk on the record, and the fee a return charged (Q136, Q321).
  "recordDesk.title": "Desk",
  "recordDesk.scan": "Scan a copy or a library card",
  "recordDesk.returned": "Returned.",
  "recordDesk.lent": "Lent.",
  // Q322: the reader whose hold the pickup filled is not left waiting on nothing.
  "recordDesk.pickupCancelled":
    "The pickup set aside for the other reader is cancelled. A hold it filled keeps its place in this title's queue.",
  "recordDesk.lendAndCancel": "Lend it anyway and cancel the pickup",
  "recordDesk.askAnAdminHeld":
    "Ask an admin to lend a copy set aside for another reader.",
  "recordDesk.refused.lentToAnother":
    "This copy is on loan to another patron. Return it at the desk first.",
  "recordDesk.refused.lost":
    "This copy is recorded as lost. Scan it back in at the desk, which finds it.",
  "recordDesk.fee.title": "Fee charged",
  "recordDesk.fee.charged":
    "This return charged {amount}. Owed in all now: {owed}.",
  "recordDesk.fee.collected": "Collected now",
  "recordDesk.fee.leaveOpen": "Leave open",
  // Ticket 825 phase 9: the record hands the patron to a phone or station (Q137).
  "recordDesk.phone.open": "Scan with a phone",
  "recordDesk.phone.title": "Scan with a phone",
  "recordDesk.phone.qr": "Hold code for this patron",
  "recordDesk.phone.worksOnce":
    "Scan this code at the desk on a phone or station. It works once, until {time}.",
  "recordDesk.phone.failed": "The code could not be made. Try again.",
  // Q133: the label stops anybody writing what they would not show.
  "patronNotes.title": "Staff notes",
  "patronNotes.mayAsk": "The patron may ask to read this.",
  "patronNotes.add": "Add a note",
  "patronNotes.edit": "Edit the note",
  "patronNotes.none": "No notes.",
  "patronNotes.byline": "{writer}, {date}",
  "patronNotes.edited": "Edited {date}",
  "patronNotes.deleteConfirm": "Delete this note? That cannot be undone.",
  "patronNotes.couldNotSave": "Could not save the note.",
  // Ticket 851 (Q390): the reason is staff's, the message the patron reads at sign in.
  "patronBlocks.title": "Blocks",
  "patronBlocks.none": "No blocks.",
  "patronBlocks.inForce.until": "Blocked from borrowing through {date}.",
  "patronBlocks.inForce.untilLifted": "Blocked from borrowing until lifted.",
  "patronBlocks.inForce.overdue":
    "Blocked from borrowing while loans are overdue.",
  "patronBlocks.kind.manual": "Block",
  "patronBlocks.kind.suspension": "Suspension",
  "patronBlocks.lateBy": "Days late: {days}, due {date}",
  "patronBlocks.declaredLost": "Declared lost",
  "patronBlocks.through": "through {date}",
  "patronBlocks.untilLifted": "until lifted",
  "patronBlocks.ended": "Ended",
  "patronBlocks.patronReads": "The patron reads: {message}",
  "patronBlocks.byline": "{placer}, {date}",
  "patronBlocks.lift": "Lift",
  "patronBlocks.remove": "Remove",
  "patronBlocks.liftConfirm":
    "Lift this block? It ends now and stays on the record.",
  "patronBlocks.lifted": "Lifted by {lifter}, {date}",
  "patronBlocks.liftedOn": "Lifted {date}",
  "patronBlocks.removeConfirm": "Delete this block from the record?",
  "patronBlocks.add": "Block borrowing",
  "patronBlocks.reason": "Reason, for staff",
  "patronBlocks.message": "Message the patron reads at sign in (optional)",
  "patronBlocks.endsOn": "Last day (blank to block until lifted)",
  "patronBlocks.place": "Place the block",
  "patronBlocks.couldNotSave": "Could not save the block.",

  // ── Authors ─────────────────────────────────────────────────────────────
  "authors.title": "Authors",
  "authors.label": "Author",
  "authors.explain":
    "Everybody credited on the shelf. Names come from what each book says, so one person can appear twice: fold the spellings together and the books stay exactly as they are.",
  "authors.search": "Search authors",
  "authors.searchPlaceholder": "Name",
  "authors.bookCount": "{count} books",
  "authors.none": "No authors yet",
  "authors.noneHint": "Add a book with an author and they will show up here",
  "authors.noMatches": "No author matches that",
  "authors.couldNotLoad": "Could not load the authors.",
  "authors.alsoSpelled": "Also spelled: {spellings}",
  "authors.mergedFrom": "Folded in: {spelling}",
  "authors.undo": "Undo this merge",
  "authors.browse": "Show these books",
  "authors.wikipediaOn": "Read about {name} on Wikipedia",
  // Shown when the article we could reach is not in the reader's language. The
  // owner's rule on #89: a page they cannot read beats an absent button,
  // because it is still the right person. Naming the language is what stops
  // that being a surprise.
  "authors.wikipediaInOther": "Read about {name} on Wikipedia, in {language}",
  // The floor of the fallback chain: no Wikipedia edition holds an article, or
  // Wikidata could not be reached. The item page still names the right person.
  "authors.wikidataItem": "Look {name} up on Wikidata",
  "authors.select": "Select {name}",
  "authors.selectedCount": "{count} selected",
  "authors.keepNamed": "Keep {name}",
  "authors.suggestionsTitle": "Probably the same person",
  "authors.suggestionsExplain":
    "Uncheck anybody who does not belong, then pick the name to keep. Nothing in the books changes and you can undo it from the card afterwards.",
  "authors.keepThis": "Keep this name",
  "authors.merging": "Merging...",
  "authors.otherName": "Or a name none of them has",
  "authors.renameName": "A name to use instead",
  "authors.rename": "Rename",
  "authors.renameConfirm": 'Rename "{from}" to "{name}"?',
  "authors.otherNamePlaceholder": "Ursula K. Le Guin",
  "authors.mergeIntoOther": "Fold into this name",
  "authors.confirm": 'Fold {count} spellings into "{name}"?',
  "authors.foldedInto": 'That name is already "{name}", so they went there.',
  "authors.reasonIdentity": "the same authority record",
  "authors.reasonSpelling": "same name, spaced differently",
  "authors.reasonInitials": "an initial against a full name",
  "authors.reasonFragment": "part of a longer name",
  "authors.wouldKeep": "Fold into {name}",
  "authors.heldBack":
    "Folding all leaves this group alone: a merge somebody already made covers it. The buttons below still fold it one group at a time.",
  "authors.foldAll": "Fold the ticked groups",
  "authors.batchExplain":
    "{count} groups ticked, {spellings} spellings in all. No book is touched, and each fold can be undone from the author.",
  "authors.batchHeldBackCount":
    "{count} more are left out: a merge already made covers them.",
  "authors.batchWithdrawnCount":
    "{count} more are out until the name they would be folded into is ticked again.",
  "authors.batchConfirm": "Fold {count} groups, {spellings} spellings in all?",
  "authors.include": "Include {name}",

  // ── Duplicates ──────────────────────────────────────────────────────────
  "duplicates.title": "Possible duplicates",
  "duplicates.none": "No duplicates found",
  "duplicates.noneHint":
    "Nothing in the library looks like the same book twice",
  "duplicates.explain":
    "These look like the same book under more than one entry. Pick the one to keep and the others fold into it.",
  "duplicates.keepThis": "Keep this one",
  "duplicates.merging": "Merging...",
  "duplicates.merged": "Merged into one entry.",
  "duplicates.confirm":
    'Fold {count} entries into "{title}"? This cannot be undone.',
  // `total` is at least two wherever this shows, because the line is gated on
  // there being more groups than the ones on screen and the screen has at
  // least one. So the plural is safe here and is not in the row below.
  "duplicates.capped":
    "Showing {shown} of {total} groups. Merge these and the next ones appear.",
  // **The count rides in parentheses**, the same remedy as
  // `fallback.keepAllForNow`: this catalogue interpolates and does not
  // inflect, and the smallest number this row can carry is one, because a
  // group one over the member cap withholds exactly one entry.
  "duplicates.moreInGroup":
    "More entries in this group, left for a second pass ({count})",
  "duplicates.notYours":
    "Not added by you. It can be the one kept, but only the member who added it or an admin can fold it into another.",
  "duplicates.couldNotLoad": "Could not check for duplicates.",
  "duplicates.onLoan":
    "Out on loan. It can be the one kept, but it can be folded into another only once it is returned.",
  "duplicates.refused.onLoan":
    "A copy went out on loan while this page was open, so nothing was merged. It is marked below: keep that one, or return it first.",
  "duplicates.moveTo": "Move this copy to",
  "duplicates.move": "Move",
  // **The one home of what a move does to the title it leaves** (owner, Q235):
  // the server deletes a title whose last copy moves away, and this
  // sentence is the whole of what the page says about it.
  "duplicates.moveConfirm":
    'Move this copy to "{title}"? Only this copy moves. If it is the last copy of its title, that title is removed, and anyone waiting for it or listing it is moved to "{title}".',
  "duplicates.moved": "Copy moved.",
  "duplicates.refused.privateTitle":
    "That title is private, and this copy would show it to somebody who cannot see it now. Nothing was moved.",
  "duplicates.refused.setBook":
    "A vendor's licensed ebook never shares a title with another copy. Nothing was moved.",

  // ── Bulk actions ────────────────────────────────────────────────────────
  "bulk.more": "More actions",
  "bulk.addTag": "Add tag",
  "bulk.removeTag": "Remove tag",
  "bulk.setStatus": "Set reading status",
  "bulk.setLocation": "Set location",
  "bulk.setCollection": "Put in a collection",
  "bulk.clearCollection": "Take out of every collection",
  "bulk.delete": "Delete",
  "bulk.deleteConfirm":
    "Move {count} books to the trash? A copy out on loan stays where it is.",
  "bulk.deleteResult":
    "{updated} moved to the trash, {unchanged} left because out on loan, {skipped} skipped.",
  "bulk.chooseTag": "Choose a tag",
  "bulk.locationPrompt": "Where are these books?",
  "bulk.apply": "Apply",
  "bulk.setCondition": "Set condition",
  "bulk.setLending": "Set lending",
  "bulk.setFormat": "Set format",
  "bulk.setPurchaseSource": "Set where bought",
  "bulk.purchaseSourcePrompt": "Where were these books bought?",
  "bulk.setPurchasedAt": "Set purchase date",
  "bulk.fromList": "Select from a list",
  "bulk.listLabel": "Scanned or pasted codes",
  "bulk.listHint":
    "Labels, existing numbers or ISBNs, one per line. Each adds the copies it names to the selection.",
  "bulk.listTooLong": "At most {max} codes at once.",
  "bulk.listSelect": "Add to the selection",
  "bulk.listResult": "Copies named by the list: {count}.",
  "bulk.listUnknown": "Not found: {codes}",

  // ── Rapid intake ────────────────────────────────────────────────────────
  "rapid.title": "Rapid mode",
  "rapid.start": "Scan several",
  "rapid.stop": "Finish scanning",
  "rapid.explain":
    "Keep scanning. Each book is looked up and queued, and you confirm the whole batch at the end.",
  "rapid.queued": "{count} in the queue",
  "rapid.lookingUp": "Looking up...",
  "rapid.reading": "{name} is being read...",
  "rapid.notFound": "Not found: {isbn}",
  "rapid.listed": "Waiting for the lookup: {isbn}",
  "rapid.notReached": "Catalogues not reached: {isbn}",
  "rapid.duplicate": "Already scanned",
  "rapid.alreadyInLibrary": "Already in the library",
  "rapid.reviewTitle": "Review {count} books",
  "rapid.addAll": "Add all",
  "rapid.adding": "Adding...",
  "rapid.progress": "{done} of {total}",
  "rapid.stopAdding": "Stop",
  "rapid.discard": "Discard",
  "rapid.added": "{count} added. {failed} still below, with the reason.",
  // **Says what is still there as well as what was done.** A member who stops
  // a batch of three hundred at forty is asking to keep the other two hundred
  // and sixty, and a sentence naming only the forty reads as a run that went
  // wrong.
  "rapid.addedStopped":
    "Stopped. {count} added, and {failed} could not be. Everything it did not reach is still in the queue.",
  // **Says what was lost and what was not.** The books are in the catalogue;
  // what did not get recorded is where their files are, which is the one thing
  // a folder pick is for beyond the metadata. Named as a second pick rather
  // than as a retry, because there is no control that retries one.
  "rapid.unreferenced":
    "{count} of those were added without where their file is. Picking the folder again records it.",
  // **Says what the batch did instead**, because a member who picked the same
  // folder twice is checking that nothing was doubled. Names the exception
  // `rapid.filesLeft` counts, without which the sentence is false for them.
  "rapid.alreadyHeld":
    "{count} were already in your library, so they were not added again. Where their files are was recorded, except where another book already held the location.",
  // **Says why a row left the queue unrecorded**, because adding it again is
  // refused the same way: the book is full, not failed.
  "rapid.atCeiling":
    "{count} were already in your library and already hold as many file locations as a book can, so where some of their files are was not recorded.",
  // **Counts the files the sentences above leave out**: another Book holds
  // each one's location, often a printed copy that carried it before the
  // landing rule, and the server keeps a location on one Book.
  "rapid.filesLeft":
    "Files whose location another book in your library already holds, so they were left there: {count}.",
  "rapid.inYourLibrary":
    "Already in your library. Adding only records where its file is and adds no book.",
  "rapid.removeFromQueue": "Remove {label} from the queue",
  // **The words say what cannot be undone later, because this row is where it
  // still can be.** No route clears the column once a book is written, so
  // "Add all" is the last moment a member can take a subject off, and a
  // summary saying only "Subjects" would not tell anybody that.
  //
  // **The count reads the same at one and at many**, this screen's convention
  // and the reason the audiobook summary below renders only above one. It
  // cannot do that here: one subject still has to be shown and taken off, so
  // the count moves out of the leading position instead. `rapid.reviewTitle`
  // above is an older offender and is left alone here.
  "rapid.subjects": "Subject words from the file: {count}. Show them.",
  // The whole subject in the label, `identifier.remove`'s reason: a bare
  // "Remove" repeats on every chip, and one file states several.
  "rapid.removeSubject": "Remove the subject {subject} from {label}",
  "rapid.nothingScanned": "Nothing scanned yet",

  // ── Adding books from their files ───────────────────────────────────────
  // ── A pasted or uploaded list of ISBNs ──────────────────────────────────
  "isbnList.title": "Add from a list of ISBNs",
  "isbnList.explain":
    "Paste ISBNs or pick a text file of them, separated by lines, spaces or commas; a list may bring the queue's entries that wait for a lookup up to {limit}, picked files not yet looked up included. Each one is looked up in the catalogues at the same pace as picked files, and the books wait in the queue for you to review before anything is added.",
  "isbnList.pasteLabel": "ISBNs",
  "isbnList.submit": "Look these up",
  "isbnList.fileLabel": "Or pick a text or CSV file",
  "isbnList.queued": "ISBNs queued for the lookup: {count}",
  "isbnList.invalid":
    "Not ISBNs, because the check digit does not match, so not looked up: {count}",
  "isbnList.repeated": "Written more than once, queued once: {count}",
  "isbnList.ignored":
    "Words and numbers that are not shaped like an ISBN, passed over: {count}",
  "isbnList.tooMany":
    "This list holds {count} ISBNs, and one list may hold {limit}. Split it and hand it over in parts.",
  "isbnList.invalidMore": "And {count} more, not shown.",
  "isbnList.noRoom":
    "This list holds {count} ISBNs, and {room} more can join the queue now: what waits there for a lookup, picked files included, may reach {limit}. Hand over fewer, or the rest once the queue has been looked up.",
  "isbnList.fileTooLarge": "This file is too large to be a list of ISBNs.",
  "isbnList.fileUnreadable": "This file could not be read.",

  "file.title": "Add from a file",
  // **The last sentence says what the press does and not only what it refuses.**
  // "Never uploaded" was the whole of it, and it stayed true when a folder pick
  // began recording where a file is: the file does not leave the browser and
  // its name and folder do, on a book everybody in the library can see.
  // Somebody deciding whether to point at a folder is deciding about that.
  //
  // **"A book that is one file" is the scope and not a hedge.** An audiobook is
  // a folder of chapters standing as one book, and nothing records where those
  // are: `ScannedEntry.reference` says why. A sentence promising it for every
  // book would be false on exactly the pick that has the most files in it.
  //
  // **The subject clause is here rather than on the confirm card because the
  // card renders on one path and this panel renders on every one of them.**
  // A folder pick writes several hundred books behind one confirmation and
  // never draws the card at all, so a disclosure only on the card would be
  // absent on exactly the path that stores the most. It says both halves,
  // because they differ by path and a member choosing between them is choosing
  // between those two outcomes: one book at a time is reversible before the
  // press, a folder is not reversible afterwards at all.
  "file.explain":
    "Pick book files, or a whole folder, and Endpaper reads what it can out of them. Anything a file does not say is looked up by its name, and a file that names its ISBN can be looked up by it, as a scanned barcode is. The files are read here in your browser and are never uploaded. From a folder, a book that is one file also gets that file's name, the folders above it and a fingerprint of the file saved on it, so you can find it again, and everyone who can see the book can see them. The fingerprint is computed here from up to 12 KiB of the file. A file's own subject words are saved on the book too: adding one book at a time you can take them off first, and from a folder the only way to take one off afterwards is to remove the book. A folder with a Calibre library's metadata.db at its top is read through that index instead: one book for each book in the library, with every one of its files. If the index cannot be read, the folder is read file by file and this page says so. Picking a folder again checks the files saved from any folder of that name, whoever saved them: one still there is noted as found, and the ones not found are listed, each linked to its book, and marked missing only when you press to. A folder holding none of them is taken for a different folder with the same name.",
  "file.indexUnread":
    "This folder holds a metadata.db that could not be read as a Calibre library's index, so its files were read one by one and a book with several formats may appear once for each file. A library caught while something was writing to it reads like this: pick a copy of the library folder taken while Calibre and anything else writing to it were closed.",
  "file.unindexed":
    "Book files in this folder that the library's index does not name were left out ({count}). Pick them on their own to add them.",
  "file.pickLabel": "Book files",
  "file.readingFiles": "Reading the files you picked...",
  "file.notAnEpub": "Not an EPUB file.",
  "file.notAMobi": "Not a Kindle or Mobipocket file.",
  "file.notAnFb2": "Not a FictionBook file.",
  "file.notAComic": "Not a comic archive.",
  "file.notAPdf": "Not a PDF file.",
  "file.damaged": "This file is damaged and could not be opened.",
  "file.protected": "This file is protected, so its metadata cannot be read.",
  "file.tooLarge": "This file is too large to read here.",
  "file.unsupported": "This file uses a format Endpaper cannot open.",
  "file.noInflate": "This browser is too old to read compressed book files.",
  "file.noTitle": "This file carries no title.",
  "file.unreadable": "This file could not be read.",

  // ── The filename and folder fallback ────────────────────────────────────
  // Every count here is written so that one and many read the same, because
  // this catalogue has no plural rules and is not getting any.
  "fallback.skipped":
    "{count} passed over, because Endpaper reads no format of theirs.",
  "fallback.lookUp": "Look up {count} in the catalogues",
  // **The disclosure lives on the control that does it.** The panel above says
  // the files are never uploaded, which is true and, read next to a button
  // offering a lookup, invites the reading that the lookup is local too. It is
  // not: the names, any ISBN a file states, an audiobook's tagged title and
  // author, and a scanned barcode the first lookup could not get answered, go
  // to the same public catalogues a title search and a scanned barcode reach.
  // The tags are file content rather than a name, which is why they are named.
  "fallback.pace":
    "The file names, any ISBN a file states, the title and author an audiobook's tags name (or its folder name, where it has none), the ISBN of any scanned barcode that reached no catalogue, and any ISBN from a list are sent to the catalogues Endpaper searches; the files are not. Paced, so that one folder cannot spend a whole library's budget at once. Roughly {minutes} min.",
  // **Written to stand alone, because that is how it usually renders.** The bulk
  // keep clears the queue, so nothing is waiting and the paragraph above is off
  // the screen: every fact this press discloses is in this string on its own,
  // the names go, the files do not, it is paced, and roughly how long for. It is
  // a second string rather than the one above because both controls are on
  // screen together after a run is stopped partway, and a paragraph printed
  // twice is read once.
  "fallback.paceAgain":
    "The same file names, audiobook tags and audiobook folder names go to the same catalogues a second time, and the files themselves still do not. Paced the same way. Roughly {minutes} min.",
  "fallback.stop": "Stop looking up",
  "fallback.progress": "Asked {done} of {total}",
  "fallback.searching": "Asking the catalogues...",
  "fallback.fromTheName": "From the file name",
  "fallback.notInCatalogues":
    "Not in the catalogues, kept under its file name.",
  "fallback.lookupFailed":
    "The catalogues could not be reached, kept under its file name.",
  "fallback.notInCataloguesAsStated":
    "Not in the catalogues, kept as the file describes it.",
  "fallback.lookupFailedAsStated":
    "The catalogues could not be reached, kept as the file describes it.",
  "fallback.keptTheName": "Kept under its file name.",
  // **The two sentences a member has to be able to tell apart**, and they differ
  // by the words "for now": the one above is an answer about that book and is
  // never asked again, this one is a queue cleared in bulk and comes back.
  "fallback.keptForNow":
    "Kept under its file name for now, and can be looked up again.",
  "fallback.aboutEbooks":
    "Most catalogues list printed books, so a book that exists only as a file is often in none of them. Nothing has failed: those are added under the name they had, or as their file describes them, and can be edited afterwards.",
  "fallback.matches": "Possible matches: {count}",
  "fallback.stillToDecide":
    "{count} still to decide. Add all leaves those in the queue.",
  // **The count rides in parentheses**, because this catalogue has no plural
  // rules and "Keep all 1 names" is what a count inside the sentence costs.
  "fallback.keepAllForNow": "Keep those file names for now ({count})",
  // **What the press costs, said before it is pressed, with the way back named
  // rather than described.** The records go off the screen and the catalogues
  // are what holds them, so the way back is a second run rather than an undo.
  // "May", because that run is offered rather than automatic: the budget is
  // spent when somebody presses it and not by this press.
  "fallback.keepAllNote":
    "Nothing is discarded: those rows keep their file names and Add all takes them. Asking the catalogues again is offered afterwards, and a second pass may spend that budget again.",
  // **What the press left behind, where the press was.** A control that
  // disappears is not an acknowledgement, and of two hundred and fifty kept rows
  // a member sees six through the scroller.
  "fallback.keptForNowCount":
    "Kept under their file names for now ({count}). Add all takes them.",
  "fallback.lookUpAgain":
    "Ask the catalogues again about those names ({count})",
  "fallback.use": "Use",
  // **Names the record and the row, because either alone collides.** The row
  // alone is the same on all five records inside it; the record alone is the
  // same on two rows a catalogue answered alike, and a folder holding
  // `Dune.epub` beside `Dune.mobi` is two rows with one top match.
  // **`{record}` and not `{title}`**: it carries the whole line, the title, the
  // author and the year, which is what a translator has to know to place it.
  "fallback.useFor": "Use the record {record} for {label}",
  // **Says that it is final**, which it is and the bulk keep beside it is not:
  // this row is a member's answer about this book and is never offered again.
  "fallback.keep": "Keep this name and stop asking",
  // **The visible word is the same on every row and the accessible name is
  // not**, which is `fallback.useFor`'s reason one control over: a queue of
  // thirty files still deciding renders thirty of these, and somebody
  // navigating by button list met thirty called "Keep this name and stop
  // asking". Named by the row's label rather than by a record's title, because
  // this press is about the file and the records are what it rejects.
  "fallback.keepFor": "Keep the name {label} and stop asking",
  "fallback.pickFolderLabel": "A whole folder of books",

  // ── Audiobooks, where one book is many files ────────────────────────────
  // Written so that one and many read the same, like every count above.
  // **Not "added".** Nothing on this screen is written until "Add all", and
  // past tense on a row above that button reads as a write that has happened.
  "audio.grouped": "{count} files, as one audiobook. Show them.",
  "audio.split": "Add them as separate books instead",
  "audio.splitFor": "Add the files of {label} as separate books instead",
  "audio.noTags": "This audio file carries no tags.",
  "audio.unreadable": "This audio file's tags could not be read.",

  // ── Loan due dates ──────────────────────────────────────────────────────
  "loans.dueDate": "Due back",
  "loans.dueOn": "Due {date}",
  "loans.readingRoom": "Reading room",
  "loans.readingRoomBackBy": "Reading room, back by {time}",
  "loans.backBy": "Back by {time}",
  "loans.readingRoomDue":
    "Lent for the day in the reading room: due back at closing.",
  "loans.noDueDate": "No date",
  "loans.overdue": "Overdue",
  "loans.overdueSince": "Overdue since {date}",
  // Two whole phrases per number rather than one with a plural rule, which is
  // the pattern `public.resultCount` already uses: there is no plural engine
  // here on purpose, and German agrees with English about which two forms it
  // needs. The badge falls back to `overdueSince` below a day, where the day
  // count is 0 and says nothing.
  // The day count **and** the date, not the count instead of it. The count is
  // what tells a week from a year at a glance and the date is what a person
  // needs to write to a borrower, and the first version of this row dropped
  // the date from every overdue row past its first day: the only other place
  // the deadline appears is `dueOn`, which is gated on the loan not being
  // overdue, so there was nowhere left for it to show.
  "loans.overdueByDaysSince": "{days} days overdue, since {date}",
  "loans.overdueByOneDaySince": "1 day overdue, since {date}",
  // How long the book has been away, on every open loan, deadline or not.
  "loans.outFor": "Out for {days} days",
  "loans.outForOne": "Out for 1 day",
  "loans.overdueOnly": "Overdue only",
  "loans.overdueBanner": "{count} loans need chasing.",
  "loans.chaseThem": "Show them",

  // ── The overdue page ────────────────────────────────────────────────────
  //
  // #102. The library page keeps the reminder and this holds the detail. The
  // delivery lines below describe a channel and never a loan: the health
  // record is written once per sender per run and carries no loan id, so a
  // sentence implying a receipt for one book would be one this app cannot
  // support. `overdue.deliveryNote` is what stops it being read that way.
  "overdue.title": "Overdue",
  "overdue.couldNotLoad": "The overdue list could not be loaded.",
  "overdue.none": "Nothing is overdue",
  "overdue.noneHint": "Every book that is out is still within its date.",
  "overdue.switchedOff": "The in app reminder is switched off",
  "overdue.switchedOffHint":
    "An admin can switch it back on under Lending. Only this page is affected: any channel that sends outward carries on, and the loans themselves are still on the loans page.",
  "overdue.capped": "Showing the {shown} most overdue of {total}.",
  "overdue.deliveryTitle": "Reminder channels",
  "overdue.deliveryNote":
    "Endpaper records what each channel did on its last run. It does not record which reminder reached which borrower, so these lines are about the channel and not about any one loan below.",
  "overdue.deliveryNone": "No channel sends these reminders anywhere.",
  "overdue.deliveryUnreadable":
    "The channel record could not be read, so this says nothing about whether reminders are going out.",

  // ── The copy itself ─────────────────────────────────────────────────────
  "copy.title": "This copy",
  "copy.hint": "What you own, rather than what the book is.",
  "copy.format": "Format",
  "copy.format.unset": "Not recorded",
  "copy.format.hardcover": "Hardcover",
  "copy.format.paperback": "Paperback",
  "copy.format.ebook": "Ebook",
  "copy.format.audiobook": "Audiobook",
  "copy.format.comic": "Comic",
  "copy.format.other": "Other",
  "copy.condition": "Condition",
  "copy.condition.unset": "Not recorded",
  "copy.condition.new": "As new",
  "copy.condition.good": "Good",
  "copy.condition.fair": "Fair",
  "copy.condition.poor": "Poor",
  "copy.condition.ex_library": "Ex-library",
  "copy.condition.damaged": "Damaged",
  "copy.price": "Price paid",
  "copy.priceInvalid": "Write a price like 12.99, or leave it empty.",
  "copy.currency": "Currency",
  "copy.purchasedAt": "Bought on",
  "copy.purchaseSource": "Bought from",
  "copy.acquisition": "Acquired by",
  "copy.acquisition.unset": "Not recorded",
  "copy.acquisition.bought": "Purchase",
  "copy.acquisition.donated": "Donation",
  "copy.acquisition.exchanged": "Exchange",
  "copy.acquisition.deposit": "Deposit",
  "copy.acquisition.other": "Other",
  "copy.save": "Save copy details",
  "copy.purchaseSourcePlaceholder": "The Oxfam on the high street",
  "copy.callNumber": "This copy's own call number",
  "copy.callNumberPlaceholder": "Leave empty to use the title's",
  "copy.volume": "Volume or part",
  "copy.volumePlaceholder": "Vol. 3, Disc 2",
  "copy.alert": "Alert at the scan",
  "copy.alertPlaceholder": "Check the map is in the pocket",
  "copy.alertHint":
    "Shown to whoever scans the copy, a borrower at a station too. Say nothing about a person.",
  "copy.materials": "Accompanying materials",
  "copy.materialsPlaceholder": "1 CD, 1 map",
  "copy.existingNumber": "Existing number",
  "copy.existingNumberHint":
    "The number already stamped or written in this copy, if it has one. A scan finds the copy by it.",
  "copy.existingNumberShape":
    "Use letters and digits, with a dot, a slash or a hyphen between them.",
  "copy.existingNumberMisread":
    "This reads as an accession number, a library card or an ISBN, so a scan would misread it.",
  "copy.existingNumberTaken": "Another copy already carries this number.",

  // ── Accession numbers ───────────────────────────────────────────────────
  "accession.label": "Accession number",
  "accession.pencil": "Pencil it inside the cover until a label is printed.",
  "accession.lastSeen": "Last seen in a stocktake on {date}",
  "accession.assign": "Give accession numbers",

  // ── Printing labels ─────────────────────────────────────────────────────
  // The print dialog, opened from the library's selection and from one copy.
  // No plural engine here, so each count rides after a colon or in brackets.
  "labels.print": "Print labels",
  "labels.printOne": "Print a label",
  "labels.title": "Print labels",
  "labels.kind": "Label",
  "labels.kind.spine": "Spine label",
  "labels.kind.item": "Item label with barcode",
  "labels.scheme": "Classification",
  "labels.stock": "Label sheet",
  "labels.stockOption": "{name}: {count} a sheet, {width} by {height} mm",
  "labels.startAt": "Start at label",
  "labels.startAtHint":
    "Counted across from the top left, so a sheet already partly used can go through again.",
  "labels.startAtOutOfRange": "This sheet holds labels 1 to {count}.",
  "labels.authorMark": "Author mark under the call number",
  "labels.callNumber": "Call number above the barcode",
  "labels.location": "Shelf location",
  "labels.planning": "Laying out the sheet...",
  "labels.summary": "Labels to print: {count}. Sheets: {pages}.",
  "labels.skipped": "Could not be found: {count}.",
  "labels.refusedTitle": "No label for these ({count})",
  "labels.refusal.notOwned": "Not owned",
  "labels.refusal.withdrawn": "Withdrawn",
  "labels.refusal.lost": "Lost",
  "labels.refusal.noCallNumber": "No number in this classification",
  "labels.refusal.noAccession": "No accession number yet",
  "labels.refusal.doesNotFit": "Too long for this label",
  "labels.refusal.cannotDraw": "Holds characters the label font cannot print",
  "labels.assignFailed": "The accession numbers could not be given.",
  "labels.download": "Download the PDF",
  "labels.printFailed": "The PDF could not be made.",
  "labels.sendToPrinter": "Send to the label printer",
  "labels.sentToPrinter": "Queued for the printer: {count}.",
  "labels.sendFailed": "The job could not be queued.",
  "labels.planFailed": "The sheet could not be laid out.",
  "labels.sheetsFailed": "The label sheets could not be loaded.",
  "labels.tooMany": "Too many requests. Try again in {seconds} seconds.",
  "labels.profile": "Printer",
  "labels.noProfile": "No printer profile",
  "labels.filterLabel": "Labels",
  "labels.filterAll": "Labels: any",
  "labels.filterNoSpine": "No spine label yet",
  "labels.filterNoItem": "No item label yet",
  "labels.confirmTitle": "Which labels came out of the printer?",
  "labels.confirmHint":
    "Untick any that jammed or were not printed. Only the ticked copies are marked.",
  "labels.printedOne": "{title}, sheet {page}, label {slot}",
  "labels.markPrinted": "Mark {count} as printed",
  "labels.markedPrinted": "Marked as printed: {count}.",
  "labels.notMarked": "Not marked: {count}.",
  "labels.confirmFailed": "The labels could not be marked as printed.",
  "labelSetup.title": "Label sheets and printers",
  "labelSetup.explain":
    "Sheets of your own beside the built in ones, and how far each printer misses a sheet. Every member who prints labels is offered both.",
  "labelSetup.stocksTitle": "Label sheets",
  "labelSetup.stockSummary":
    "{count} a sheet, {width} by {height} mm, {symbology}",
  "labelSetup.builtIn": "Built in",
  "labelSetup.name": "Name",
  "labelSetup.symbology": "Barcode",
  "labelSetup.pageWidth": "Page width (mm)",
  "labelSetup.pageHeight": "Page height (mm)",
  "labelSetup.columns": "Labels across",
  "labelSetup.rows": "Labels down",
  "labelSetup.labelWidth": "Label width (mm)",
  "labelSetup.labelHeight": "Label height (mm)",
  "labelSetup.left": "Left margin (mm)",
  "labelSetup.top": "Top margin (mm)",
  "labelSetup.pitchAcross": "Pitch across (mm)",
  "labelSetup.pitchDown": "Pitch down (mm)",
  "labelSetup.cornerRadius": "Corner radius (mm)",
  "labelSetup.addStock": "Add sheet",
  "labelSetup.profilesTitle": "Printer profiles",
  "labelSetup.profilesExplain":
    "Print a calibration page, measure how far the outlines sit from the cut labels, and enter that here. Up to 5 mm either way.",
  "labelSetup.noProfiles": "No printer profile yet.",
  "labelSetup.profileSummary": "{right} mm right, {down} mm down",
  "labelSetup.right": "Right (mm)",
  "labelSetup.down": "Down (mm)",
  "labelSetup.addProfile": "Add printer",
  "labelSetup.calibrationTitle": "Calibration page",
  "labelSetup.calibrationExplain":
    "One sheet with every label's outline and a cross on each corner. Print it on the sheet itself.",
  "labelSetup.calibrate": "Download a calibration page",
  "libraryProfile.title": "Name and opening hours",
  "libraryProfile.explain":
    "Anyone who reaches this address can read the name and the hours while library mode is on: the Lectern shows them before anybody signs in.",
  "libraryProfile.name": "Library name",
  "libraryProfile.nameHint": "Printed at the top of every library card.",
  "libraryProfile.timeZone": "Library time zone",
  "libraryProfile.timeZoneHint":
    "The hours, due dates and late days are read in this zone. Filled in from the server's; correct it if the library is elsewhere.",
  "libraryProfile.showHours": "Publish opening hours",
  "libraryProfile.showHoursHint":
    "When off, no hours are shown anywhere and saving removes the table. When on, each day takes up to two spans; a day with none is closed.",
  "libraryProfile.addSpan": "Add a span",
  "libraryProfile.removeSpan": "Remove this span",
  "libraryProfile.opens": "Opens",
  "libraryProfile.closes": "Closes",
  "libraryProfile.closed": "Closed",
  "libraryProfile.exceptionsTitle": "Holidays and closures",
  "libraryProfile.exceptionsExplain":
    "A date listed here replaces its weekday. Dates more than 400 days past are removed when you save.",
  "libraryProfile.exceptionDate": "Date",
  "libraryProfile.addException": "Add a date",
  "libraryProfile.removeException": "Remove this date",
  "libraryProfile.closuresTitle": "Closed periods and yearly closures",
  "libraryProfile.closuresExplain":
    "The library is closed from the first day to the last; leave the last empty for one day. A closure kept every year closes on the same dates each year from its first year on. A date listed above opens or shortens a day inside one.",
  "libraryProfile.closureFirst": "From",
  "libraryProfile.closureLast": "To",
  "libraryProfile.closureYearly": "Every year",
  "libraryProfile.addClosure": "Add a closure",
  "libraryProfile.removeClosure": "Remove this closure",
  "libraryProfile.faultClosureEndsFirst": "This closure ends before it starts.",
  "libraryProfile.faultClosureTooLong": "A closure spans at most 366 days.",
  "libraryProfile.preview": "As a Lectern shows it: {line}",
  "libraryProfile.faultClosesFirst": "A span here closes before it opens.",
  "libraryProfile.faultOverlap": "Two spans here overlap.",
  "libraryProfile.faultRepeatedDay": "This date is listed twice.",
  "libraryProfile.fixMarked": "Correct the marked days to save.",
  "libraryProfile.refused":
    "The server refused these hours or this time zone. Reload the page and check them.",
  "libraryProfile.save": "Save name and hours",
  // A whole phrase for one, as `public.resultCountOne`: no plural engine here.
  "libraryProfile.moveOffer":
    "The library is closed on {count} days ahead. Loans due on them can move to the next open day.",
  "libraryProfile.moveOfferOne":
    "The library is closed on one day ahead. Loans due on it can move to the next open day.",
  "libraryProfile.move": "Move those loans",
  "libraryProfile.moved": "{count} loans moved to the next open day.",
  "libraryProfile.movedOne": "One loan moved to the next open day.",
  "libraryProfile.movedNone": "No loan out was due on those days.",
  "legal.imprint": "Imprint",
  "legal.privacy": "Privacy notice",
  "legal.accessibility": "Accessibility statement",
  "legal.links": "About this library",
  "legal.address": "Address",
  "legal.unwritten": "This page has not been written yet.",
  "legal.elsewhere": "This page is published at {link}.",
  "legal.conformanceFull":
    "This website is fully compliant with the accessibility requirements.",
  "legal.conformancePartial":
    "This website is partially compliant with the accessibility requirements.",
  "legal.conformanceNone":
    "This website is not compliant with the accessibility requirements.",
  "legalPages.title": "Legal pages and address",
  "legalPages.explain":
    "Anyone can read these while library mode is on: the public catalogue, the sign in, join and password reset pages and the Lectern link to them. Write a page here, or give the address where the library already publishes it. A page with neither is not linked.",
  "legalPages.address": "Postal address",
  "legalPages.addressHint": "One line of the address to a line.",
  "legalPages.text": "Text",
  "legalPages.textHint":
    "Plain text or markdown: a heading starts with #, a list item with a hyphen; **bold** and [words](https://...) work too.",
  "legalPages.link": "Or the address where it is published",
  "legalPages.linkHint":
    "Starts with http:// or https://. Where given, the link goes there rather than to the text.",
  "legalPages.conformance": "Conformance status",
  "legalPages.conformanceUnset": "Not stated",
  "legalPages.conformanceFull": "Fully compliant",
  "legalPages.conformancePartial": "Partially compliant",
  "legalPages.conformanceNone": "Not compliant",
  "legalPages.conformanceMissing":
    "A published accessibility statement must state its conformance status. Choose one once an audit or a self assessment says which.",
  "legalPages.refused":
    "The server refused these pages. A link must start with http:// or https://.",
  "legalPages.save": "Save legal pages",
  "openingHours.openToday": "Open today {spans}",
  "openingHours.closedToday": "Closed today",
  "openingHours.span": "{opens} to {closes}",

  // ── The Lectern's welcome screen ────────────────────────────────────────
  "settings.welcome.title": "Welcome screen",
  "settings.welcome.summary":
    "What a Lectern shows while nobody is using it: up to five pictures, or a pattern with the time.",
  "welcome.prompt": "Search the catalogue",
  "welcomeSettings.public":
    "Anyone who can reach this address can see these pictures, the library's name and today's opening hours.",
  "welcomeSettings.imagesTitle": "Pictures",
  "welcomeSettings.imagesExplain":
    "Up to five, shown in this order. Drag one to move it.",
  "welcomeSettings.add": "Add a picture",
  "welcomeSettings.full":
    "Five pictures is the most the screen shows. Delete one to add another.",
  "welcomeSettings.reading": "Preparing the picture...",
  "welcomeSettings.unreadable":
    "This browser cannot read that picture. Save it as a JPEG or PNG and pick it again.",
  "welcomeSettings.tooLarge":
    "That picture is too large to send, even made smaller. Save it at a smaller size and pick it again, or pick another.",
  "welcomeSettings.picture": "Picture {number}",
  "welcomeSettings.editFraming": "Frame picture {number}",
  "welcomeSettings.moveUp": "Move picture {number} up",
  "welcomeSettings.moveDown": "Move picture {number} down",
  "welcomeSettings.delete": "Delete picture {number}",
  "welcomeSettings.deleteConfirm":
    "Delete picture {number}? It leaves the welcome screen at once and cannot be undone.",
  "welcomeSettings.fit.fill": "Fill",
  "welcomeSettings.fit.fit": "Fit",
  "welcomeSettings.fit.stretch": "Stretch",
  "welcomeSettings.fitLabel": "How the picture meets the screen",
  "welcomeSettings.fitHint.fill":
    "Covers the screen. Tap or drag on either frame to choose the point that stays in view; the arrow keys move it too.",
  "welcomeSettings.fitHint.fit":
    "Shows the whole picture, with the pattern beside it where the shapes differ.",
  "welcomeSettings.fitHint.stretch":
    "Shows the whole picture across the whole screen, out of proportion where the shapes differ.",
  "welcomeSettings.zoom": "Zoom",
  "welcomeSettings.editorTitle": "Framing",
  "welcomeSettings.wide": "On a wide screen",
  "welcomeSettings.tall": "On a portrait screen",
  "welcomeSettings.screenTitle": "On the screen",
  "welcomeSettings.showName": "The library's name",
  "welcomeSettings.showHours": "Today's opening hours",
  "welcomeSettings.showPrompt": "The invitation to search the catalogue",
  "welcomeSettings.profileHint":
    "The name and the hours are set under Your library.",
  "welcomeSettings.interval": "Seconds each picture stays",
  "welcomeSettings.intervalHint":
    "Between 15 and 600. A single picture stays until somebody touches the screen.",
  "welcomeSettings.pattern": "Pattern without a picture",
  "welcomeSettings.preview": "Preview",

  // ── More than one copy of the same book ─────────────────────────────────
  "copies.title": "Copies",
  "copies.count": "{count} copies of this book",
  "copies.hint":
    "A second copy is a second object: its own shelf, its own condition, its own loan.",
  "copies.thisOne": "This one",
  "copies.open": "Open",
  "copies.noShelf": "No shelf recorded",
  "copies.onLoan": "Out on loan",
  "copies.add": "Add another copy",
  "copies.adding": "Adding...",
  "copies.fromScanHint":
    "A copy takes its tags, its cover and its privacy from the book already here.",
  "copies.addFailed": "That copy could not be added.",
  "copies.loadFailed": "The other copies of this book could not be loaded.",
  "copies.badge": "{count} copies",
  "copies.howMany": "How many copies to add",
  "copies.addSeveral": "Add {count} copies",
  "copies.preset.heading": "Details for every new copy",
  "copies.preset.none":
    "Adding a delivery? Set its collection, supplier, price and date once, and every copy added here gets them.",
  "copies.preset.applies": "Every copy added here gets: {details}",
  "copies.preset.set": "Set delivery details",
  "copies.preset.edit": "Change",
  "copies.preset.clear": "Clear",

  // ── Further images of this copy ─────────────────────────────────────────
  // The images panel on the book page, beside the files.
  "coverImages.title": "More images",
  "coverImages.hint":
    "The back, the spine, a dust jacket: images of this copy kept beside the cover the shelf shows.",
  "coverImages.alt": "Image {number} of {title}",
  "coverImages.add": "Add an image",
  "coverImages.adding": "Adding...",
  "coverImages.shelve": "Show on the shelf",
  "coverImages.shelveFor": "Show image {number} on the shelf",
  "coverImages.remove": "Remove",
  "coverImages.removeFor": "Remove image {number}",
  "coverImages.removeConfirm":
    "Remove this image? Nothing brings an uploaded image back.",
  "coverImages.loadFailed": "This copy's images could not be loaded.",
  "coverImages.failed": "The images could not be changed.",

  // ── Where this copy's files are, and a file held in another format ──────
  // The Files panel on the book page and the copy offer on the scan queue.
  "files.title": "Book files",
  "files.hint":
    "Where a browser last said this book's files are. Endpaper stores the place, never the file.",
  "files.reported": "Last reported {date}",
  "files.missing": "Not found since {date}",
  "files.forget": "Forget",
  "files.forgetFor": "Forget {path}",
  "files.forgetConfirm":
    "Forget that this book's file is at {path}? Picking that folder again when scanning records it again.",
  "files.loadFailed": "Where this book's files are could not be loaded.",
  "files.forgetFailed": "That location could not be forgotten.",
  "files.swept":
    "Checked the files saved from a folder named {root}: {seen} still there, {missing} not found.",
  "files.sweptMoved":
    "{count} not at their saved place were found elsewhere in this folder by their fingerprint, so they are not listed.",
  "files.sweptNotFound": "Not found ({count})",
  "files.markMissing": "Mark these as missing",
  "files.markedMissing":
    "Marked as missing on their books ({count}). Nothing was removed; picking the folder again with a file in it clears its mark.",
  "files.sweptDifferent":
    "None of the {count} files saved from a folder named {root} is in this one, so it was taken for a different folder with the same name and nothing was checked or marked.",
  "files.sweepFailed":
    "The files saved from this folder could not all be checked or marked. What was already done is kept.",
  "rapid.heldInAnotherFormat":
    "Already in the library in another format, so the file was not attached to it.",
  // A tie between Books outside one instance: the server names neither, so
  // this sentence cannot either. A Book this member cannot see refuses
  // nothing, so it is never the reason.
  "rapid.heldUnnamed":
    "Already in the catalogue as more than one book, so it was not added.",
  "rapid.recordDiffers":
    "The catalogue lists this ISBN under another title, which may be a different book, so it is kept as the file describes it.",
  "rapid.keptTheFile": "Kept as the file describes it.",
  "rapid.theRecord": "The catalogue's record: {record}",
  "rapid.keepTheFile": "Keep the file's description",
  "rapid.keepTheFileFor": "Keep the file's description of {label}",
  "rapid.addAsCopy": "Add as its own copy ({format})",
  "rapid.addAsCopyFor": "Add {label} as its own copy",
  "format.filterAll": "Any format",

  // ── Willing to lend, and willing to talk ────────────────────────────────
  "lending.label": "Lending",
  "lending.unset": "Not recorded",
  "lending.filterAll": "Lending: any",
  "lending.happy": "Happy to lend",
  "lending.in_use": "Using it myself right now",
  "lending.never": "Never lent",
  "lending.neverWarning": "This book is marked as never lent.",
  "lending.reservedWarning":
    "This book stands on a reserved shelf and is not for loan.",
  "lending.lendAnyway": "Lend it anyway",
  "lending.damagedWarning":
    "This copy is marked damaged. Look it over before it goes out.",
  "lending.lendDamaged": "Lend it damaged",
  "lending.refusedDamaged":
    'This copy is marked damaged. To lend it all the same, tick "Lend it damaged" and lend it again.',
  "lending.approvalWarning":
    "This copy is lent only with an admin's approval. Lending it sends a request to an admin, and once they approve, the copy is put aside for collection at the desk.",
  "lending.refusedNotForLoan":
    'This book is not for loan. To lend it all the same, tick "Lend it anyway" and lend it again.',
  "lending.refusedAlreadyRequested":
    "You have already asked an admin to lend this copy, and the request is waiting for an answer.",
  // Access requests: an ebook, or an audiobook carrying a digital reference, is
  // requested and granted rather than lent.
  "access.title": "Access to this copy",
  "access.explain":
    "A digital copy is not lent: ask its holder for access. Endpaper holds no file, so the copy itself is handed over outside the app.",
  "access.request": "Request access",
  "access.pending": "You asked {holder} for access. Waiting for an answer.",
  "access.granted": "{holder} granted you access. Ask them for the file.",
  "access.declined": "{holder} declined. You can ask again.",
  "access.noHolder": "Nobody else holds this copy to ask.",
  "access.none": "Nobody has asked for access.",
  "access.waiting": "{name} is waiting for an answer",
  "access.grantedTo": "Access granted to {name}",
  "access.declinedFor": "Declined for {name}",
  "access.grant": "Grant",
  "access.decline": "Decline",
  "discuss.toggle": "I would like to talk about this book, ask me about it",
  "discuss.label": "Ask about it",
  "discuss.badge": "Talk about it",
  "discuss.others": "Ask {names} about this book.",

  // ── Importing a library ─────────────────────────────────────────────────
  "import.title": "Bring a library across",
  "import.explain":
    "A CSV or TSV export from Goodreads, LibraryThing, StoryGraph, Libib or anything else with a title column. The columns are worked out for you and shown before anything is saved.",
  "import.chooseFile": "Choose a file",
  "import.reading": "Reading the file...",
  "import.importing": "Importing...",
  "import.confirm": "Import {count} books",
  "import.previewTitle": "{count} rows read. Columns found:",
  "import.notFound": "Not found in this file: {fields}",
  "import.fieldTitle": "Title",
  "import.fieldAuthor": "Author",
  "import.fieldIsbn": "ISBN",
  "import.fieldStatus": "Reading status",
  "import.fieldRating": "Rating",
  "import.fieldDateRead": "Date read",
  "import.fieldPublisher": "Publisher",
  "import.fieldYear": "Year",
  "import.fieldPages": "Pages",
  "import.fieldFormat": "Format",
  "import.fieldTags": "Tags",
  "import.fieldBarcode": "Barcode",
  "import.fieldLocation": "Shelf location",
  "import.createMissing": "Add books that are not in the catalogue yet",
  "import.createMissingHint":
    "They arrive marked as not confirmed: an export says what somebody read, not what is on the shelf.",
  "import.applyTags": "Bring the tags across too",
  "import.applyTagsHint":
    "This file has {count} different tags. They are created here for everybody, under Your tags, and can only be removed one at a time.",
  "import.result":
    "{rowsRead} rows read, {matched} matched, {created} added, {statusesUpdated} statuses updated.",
  "import.skipped": "{count} rows had no title and were skipped.",
  "import.excluded":
    "{count} rows are marked as deleted in this file's {column} column and will not be imported.",
  "import.excludedNoColumn":
    "No column in this file marks a row as deleted, so every row is on its way.",
  // A whole phrase for one, as `public.resultCountOne`: no plural engine here.
  "import.descriptionsWithheld":
    "{count} descriptions were left as they were: each belongs to a private copy of yours whose description is shared with copies other members can see. Change them from a public copy, where there is one.",
  "import.descriptionsWithheldOne":
    "1 description was left as it was: it belongs to a private copy of yours whose description is shared with copies other members can see. Change it from a public copy, where there is one.",
  "import.excludedResult":
    "{count} rows were marked as deleted in this file and were not imported.",
  "import.readAs": "Read as a {service} export.",
  "import.readAsGeneric": "Read as a plain table, with the columns guessed.",
  "import.unmatched": "Not found in the catalogue:",
  "import.inTrash":
    "{count} rows name a book in the trash, and nothing was written for them. Put it back, or have the member who added it, or an admin if nobody did, delete it for good, and import again:",
  "import.ambiguous":
    "{count} rows match two or more books on this shelf, and nothing was written for them rather than guessing between them:",
  "import.copiesAdded":
    "{count} copies were added from the file's items, each one owned by the library. A barcode the file gave is kept as the copy's existing number.",
  "import.copiesAddedOne":
    "1 copy was added from the file's items, owned by the library. A barcode the file gave is kept as its existing number.",
  "import.copiesNotAdded":
    "{count} items of books already in the catalogue carry no barcode, so they were not added: importing the file again would have added them twice.",
  "import.copiesNotAddedOne":
    "1 item of a book already in the catalogue carries no barcode, so it was not added: importing the file again would have added it twice.",
  "import.copiesWithheld":
    "{count} items of a private book whose description other copies share were not added, as the file's other values were not written onto it.",
  "import.copiesWithheldOne":
    "1 item of a private book whose description other copies share was not added, as the file's other values were not written onto it.",
  "import.copiesOverTheCap":
    "{count} items were not added, because they are past the most copies one record or one file may make.",
  "import.copiesOverTheCapOne":
    "1 item was not added, because it is past the most copies one record or one file may make.",
  "import.items":
    "{count} rows name a copy by its barcode or shelf location. The import adds them as copies the library owns.",
  "import.copiesRefused":
    "{count} items were not added, because another copy already carries their barcode:",
  "import.barcodesDropped":
    "{count} copies were added without their old barcode, which has the shape of an ISBN, a library card or one of this library's own labels. Label them again:",

  // ── MARC (library mode) ─────────────────────────────────────────────────
  "marc.title": "Take a catalogue across",
  "marc.explain":
    "A MARCXML or ISO 2709 (.mrc) file another library exported. Records are matched on ISBN, then on author and title together, so importing the same file twice does not double the catalogue.",
  "marc.chooseFile": "Choose a MARC file",
  "marc.reading": "Reading the file...",
  "marc.importing": "Importing...",
  "marc.previewTitle":
    "{total} records in the file, {readable} this app can store.",
  "marc.alreadyHeld":
    "{count} are already on this shelf and will be filled in rather than added.",
  "marc.inTrash":
    "{count} carry an ISBN that only a book in the trash holds, and will be left alone until it is put back, or deleted for good by the member who added it, or by an admin if nobody did.",
  "marc.ambiguous":
    "{count} match two or more books on this shelf, and will be left alone rather than guessed between.",
  "marc.skipped": "{count} records have no title and will be left out.",
  "marc.items":
    "{count} items are named in the records. The import adds them as copies the library owns.",
  "marc.createMissing": "Add the {count} records this catalogue does not hold",
  "marc.createMissingHint":
    "They arrive marked as not confirmed: another library's record says that library holds the book, not this one.",
  "marc.confirm": "Import {count} records",
  "marc.confirmMatchedOnly": "Fill in {count} records already here",
  "marc.result": "{rowsRead} records read, {matched} matched, {created} added.",
  "marc.resultSkipped":
    "{count} records were left out because they have no title.",
  "marc.resultInTrash":
    "{count} records carry an ISBN that only a book in the trash holds, and nothing was written for them. Put it back, or have the member who added it, or an admin if nobody did, delete it for good, and import again:",
  "marc.resultAmbiguous":
    "{count} records match two or more books on this shelf, and nothing was written for them rather than guessing between them:",

  // ── Undo an import ───────────────────────────────────────────────────
  "importBatches.title": "Undo an import",
  "importBatches.explain":
    "Each CSV or MARC import that added books, newest first. Trashing one moves every book it added to the trash, where each can be put back. A book it only matched was here before it and stays. A book trashed, merged with another or made private since is not counted as still on the shelf.",
  "importBatches.none": "No import has added books yet.",
  "importBatches.row":
    "{origin} on {date} by {who}: {onShelf} of {added} books still on the shelf",
  "importBatches.rowNobody":
    "{origin} on {date}: {onShelf} of {added} books still on the shelf",
  "importBatches.trash": "Trash its books",
  "importBatches.confirmTitle": "Trash this import?",
  "importBatches.confirmBody":
    "The {count} books of this import still on the shelf go to the trash, even one edited, labelled or shelved since. Each can be put back from there.",
  "importBatches.trashed": "{count} books moved to the trash.",
  "importBatches.trashedSomeOut":
    "{updated} books moved to the trash, {unchanged} left because out on loan.",

  // ── Calibre library import ─────────────────────────────────────────
  "calibre.title": "Bring a Calibre library across",
  "calibre.explain":
    "Calibre keeps its index in a file called metadata.db at the root of the library folder. It carries what the feed does not: the ISBN and every other identifier, the series and the position in it, and whether a book has a file.",
  "calibre.safety":
    "Copy metadata.db somewhere else first and choose the copy. A Calibre library has one writer, and reading the live file while something is writing to it gives a half written copy. Do not start the Calibre desktop to do this.",
  "calibre.chooseFile": "Choose a copy of metadata.db",
  "calibre.reading": "Reading the library...",
  "calibre.previewTitle":
    "{total} books in the library, {importable} with a title.",
  "calibre.withIsbn": "{count} carry an ISBN.",
  "calibre.withSeries": "{count} are part of a series.",
  "calibre.withFile": "{count} have a file in the library.",
  "calibre.crossCheck": "Pick the library folder",
  "calibre.crossCheckHint":
    "Optional. Point at the library folder. Every metadata.opf in it fills in what the index left empty, and each book file the index lists is saved on its book: the file's name, the folders above it and a fingerprint computed here from up to 12 KiB of the file, so you can find it again. Everyone who can see the book can see them. No file is uploaded. The browser will ask before it hands over a folder this large. Picking the folder again checks the files saved from any folder of that name and lists the ones not found, to mark as missing with one press; nothing is removed.",
  "calibre.crossCheckResult":
    "{checked} books had a file beside them: {filled} fields filled in, {disagreed} where the two disagreed and the index was kept.",
  "calibre.progress": "{done} of {total}",
  "calibre.confirm": "Import {count} books",
  "calibre.importing": "Importing...",
  "calibre.stop": "Stop",
  "calibre.result": "{added} books added.",
  "calibre.resultStopped": "Stopped. {added} books were added before that.",
  "calibre.resultFailures": "{count} could not be added:",
  "calibre.duplicate": "already in the catalogue",
  "calibre.notAdded": "not added",
  "calibre.inTrash":
    "in the trash and not added by you; put it back, or ask the member who added it, or an admin if nobody did, to delete it for good, and import again",
  "calibre.located":
    "{count} have their files in the folder you picked, and where each file is will be saved on its book.",
  // Names the exception for `rapid.alreadyHeld`'s reason.
  "calibre.already":
    "{count} were already in your library, so they were not added again. Where their files are was recorded, except where another book already held the location.",
  "calibre.otherFormat":
    "{count} are already in your library as another kind of copy, such as a printed book, so neither the book nor where its files are was added. Pick the library folder on the Scan page to add each as its own copy.",
  "calibre.unreferenced":
    "{count} of those were added without where all of their files are. Importing again with the library folder picked records it.",
  "calibre.atCeiling":
    "{count} were already in your library and already hold as many file locations as a book can, so where some of their files are was not recorded.",
  "calibre.filesLeft":
    "Files whose location another book in your library already holds, so they were left there: {count}.",
  // `rapid.heldUnnamed` says why it names neither case.
  "calibre.heldUnnamed": "already in the catalogue as more than one book",
  "calibre.failureNotADatabase": "That file is not a SQLite database.",
  "calibre.failureDamaged":
    "That copy is damaged. A copy taken while the library was being written to looks like this: take another one.",
  "calibre.failureTooLarge": "That file is too large to read in a browser.",
  "calibre.failureNoEngine":
    "This browser could not load the reader for SQLite files.",
  "calibre.failureNotCalibre": "That database is not a Calibre library.",
  "calibre.failureEmpty": "That Calibre library has no books in it.",

  // ── Importing from a device or a store ──────────────────────────────────
  "stores.title": "Bring a library across from a device or a store",
  "stores.explain":
    "The file stays in this browser. What is read out of it is what the books say about themselves, and that is all that reaches the library. No book file is uploaded. Pick as many of these as apply: one that cannot be read costs that source and nothing else.",
  "stores.thenLookThemUp":
    "A store tells this library what the store knows, which is often a title and an identifier. Books that arrive without an ISBN can be filled in afterwards under Books from a store, further down this page.",
  "stores.kobo.name": "Kobo",
  "stores.kobo.explain":
    "A Kobo keeps its library in a file called KoboReader.sqlite, in a hidden folder named .kobo at the top of the device. Plug the reader in and pick that file.",
  "stores.kobo.choose": "Choose KoboReader.sqlite",
  // The bound travels with the claim, and it is the whole reason the claim is
  // sayable: a tolino owner reading only "Kobo" has no reason to try, and a
  // tolino owner told they are supported has been promised something nobody
  // has ever run. The two symptoms named are the two places the difference
  // would show, in the words a member could report them in.
  "stores.kobo.tolino":
    "A tolino is expected to work here as well. It runs Kobo's software and keeps the same file, and this reader was built from calibre's Kobo driver, which handles both. It has never been run against a tolino, so two things are worth reporting: books missing after an import, the ones put on the device by hand especially, and a book borrowed from the tolino shop that arrives as though it is owned.",
  "stores.playBooks.name": "Google Play Books",
  "stores.playBooks.explain":
    "Ask Google Takeout for a Play Books export and pick the zip it makes. The books inside are opened here to read what they say about themselves, and the book file itself goes nowhere.",
  "stores.playBooks.choose": "Choose a Takeout archive",
  "stores.appleBooks.name": "Apple Books",
  "stores.appleBooks.explain":
    "Apple Books keeps its library in a file whose name starts with BKLibrary and ends in .sqlite, under Library/Containers on your Mac. Copy that file out and pick the copy.",
  "stores.appleBooks.choose": "Choose a BKLibrary file",
  // Said where the copy is made, because nothing here can fix it afterwards
  // and the symptom is a library that reads as bare rather than as wrong.
  "stores.appleBooks.sidecar":
    "Copy the file ending in -wal across as well, if there is one, and keep it beside the database. Apple Books writes recent changes there, and a database copied without it can read as though the library is empty.",
  "stores.kindle.name": "Kindle for PC",
  "stores.kindle.explain":
    "Kindle for PC keeps a catalogue of your library in a file called KindleSyncMetadataCache.xml, in the app's own folder. Pick that file. No book file is opened and nothing goes near the protection on one.",
  "stores.kindle.choose": "Choose KindleSyncMetadataCache.xml",
  // Named rather than left to be discovered: a Mac owner picking this row has
  // nothing to pick, and the app gives them no other sign of that.
  "stores.kindle.windowsOnly":
    "Windows only. The Kindle app for Mac does not keep this file, so a Mac library cannot be read here yet.",
  "stores.failureNotAnAppleBooksLibrary":
    "That database is not an Apple Books library.",
  "stores.failureNotAKindleLibrary": "That file is not a Kindle catalogue.",
  "stores.adobe.name": "Adobe Digital Editions",
  "stores.adobe.explain":
    "Adobe Digital Editions keeps a record for each book it has fulfilled, as XML. On version 2 and later that is one file per book, under a Manifest folder in the Digital Editions folder; on older versions it is a single manifest.xml.",
  "stores.adobe.choose": "Choose a catalogue file",
  // Two bounds, and a member meets the first one immediately: since version 2
  // the catalogue is one file per book and this picker takes one file. The
  // second is why everything from this store arrives unconfirmed.
  "stores.adobe.oneBook":
    "On version 2 and later this reads one book per file you pick, because that is how the catalogue is written. And Adobe Digital Editions records a library loan and a purchase the same way, so books from here arrive with ownership unconfirmed rather than as books you own. You can set that yourself afterwards.",
  "stores.moonReader.name": "Moon+ Reader",
  "stores.moonReader.explain":
    "Moon+ Reader writes a backup of its library from inside the app, under Options, Backup and restore. Pick the backup file it made. What it records is the file, its title and its author; it keeps no ISBN, publisher or year.",
  "stores.moonReader.choose": "Choose a Moon+ backup",
  "stores.failureNotADigitalEditionsCatalogue":
    "That file is not an Adobe Digital Editions catalogue.",
  "stores.failureNotAMoonReaderBackup":
    "That file is not a Moon+ Reader backup.",
  "stores.reading": "Reading {file}...",
  "stores.sourceRead": "{count} books read.",
  "stores.sourceSkipped":
    "{count} more entries were not books on this account.",
  "stores.sourceRefused": "{count} books were named and could not be opened.",
  "stores.sourceLost": "{store} was skipped: {reason}",
  "stores.previewTitle": "{total} books in all, {importable} with a title.",
  "stores.progress": "{done} of {total}",
  "stores.confirm": "Import {count} books",
  "stores.importing": "Importing...",
  "stores.stop": "Stop",
  "stores.result": "{added} books added.",
  "stores.resultStopped": "Stopped. {added} books were added before that.",
  "stores.resultFailures": "{count} could not be added:",
  "stores.duplicate": "already in the catalogue",
  "stores.notAdded": "not added",
  "stores.inTrash":
    "in the trash and not added by you; put it back, or ask the member who added it, or an admin if nobody did, to delete it for good, and import again",
  "stores.failureNotADatabase": "That file is not a SQLite database.",
  "stores.failureNotAKobo": "That database is not a Kobo library.",
  "stores.failureNotAnArchive": "That file is not a zip archive.",
  "stores.failureNotATakeout": "That archive holds no Play Books book.",
  "stores.failureDamaged":
    "That file is damaged and could not be read to the end.",
  "stores.failureTooLarge": "That file is too large to read in a browser.",
  "stores.failureNoEngine":
    "This browser could not load the reader for SQLite files.",
  "stores.failureNoInflate": "This browser cannot unpack zip archives.",
  "stores.failureProtected": "That archive is password protected.",
  "stores.failureUnsupported":
    "That archive is packed in a way this cannot read.",
  // Not "the device is empty", which is a stronger claim than the reader made
  // and the wrong one to act on: a store copied off a device without the files
  // sitting beside it reads as empty and is not. Same shape as the Calibre
  // card's safety rule, and the same reason it is said to the member: they are
  // the only one who can make the copy right.
  "stores.failureEmpty":
    "That source has no books in it. If the file was copied off a device, check that everything sitting beside it came too.",

  // ── Backup ──────────────────────────────────────────────────────────────
  "backup.title": "Backup",
  "backup.explain":
    "A full copy of the library: every book, account, note, loan, reading status and cover image. The CSV export is not this. It carries one row per book and drops the rest.",
  "backup.download": "Download a backup",
  "backup.downloadFailed": "The backup could not be made.",
  "backup.restoreTitle": "Restore from a backup",
  "backup.restoreWarning":
    "Restoring replaces everything in this library. Books added since the backup was taken are gone.",
  "backup.chooseFile": "Backup file",
  "backup.restoreAction": "Restore from {name}",
  "backup.restoreConfirm":
    "Replace every book, account and cover in this library with the backup? This cannot be undone.",
  "backup.restoreFailed": "That backup could not be restored.",
  "backup.restored": "Restored {books} books and {covers} covers.",
  "backup.scheduled": "The server last took its own daily backup on {date}.",
  "backup.scheduledNone": "The server has not taken its own daily backup yet.",
  "backup.scheduledStale":
    "The server's own backup is over two days old, or there is none. The server log says why.",

  // ── Covers ──────────────────────────────────────────────────────────────
  "covers.title": "Covers",
  "covers.explain":
    "Covers are fetched once and served from this library, so a book keeps its cover even when the image service that had it goes away. Books that arrived through an import have none yet.",
  "covers.backfill": "Fetch missing covers",
  "covers.backfillFailed": "The covers could not be fetched.",
  "covers.result":
    "Looked at {examined} books and stored {stored} covers. No image service has one for {missing}.",
  "covers.unreachable":
    "{count} of them have a cover somewhere that could not be downloaded from here. They keep their link and are tried again on the next pass through the library.",
  "covers.remaining":
    "{remaining} books still to go. Run it again to carry on.",
  "covers.allDone": "Every book that could have a cover has one.",

  // ── Store identifiers ───────────────────────────────────────────────────
  "storeIdentifiers.title": "Books from a store",
  "storeIdentifiers.explain":
    "A Google Play Books export names every book by its Google Books id and carries no ISBN, so those books arrive with a title and little else. This looks each one up by that id, which is exact where matching on a title is a guess.",
  "storeIdentifiers.run": "Look up books by their store id",
  "storeIdentifiers.failed": "Those books could not be looked up.",
  "storeIdentifiers.result":
    "Looked at {examined} books and filled in {enriched}.",
  "storeIdentifiers.notFound":
    "Google has no record for {count} of them. Those ids will not resolve however often this is run.",
  "storeIdentifiers.unavailable":
    "Google did not answer for {count} of them. Run it again in a few minutes.",
  "storeIdentifiers.unresolvable":
    "{count} of them carry something that is not a Google id, so nothing was asked about those. Running it again will not change that.",
  "storeIdentifiers.remaining":
    "{remaining} books still to go. Run it again to carry on.",
  "storeIdentifiers.allDone":
    "Every book a Google id could fill in has been looked up.",

  // ── About ───────────────────────────────────────────────────────────────────
  "about.title": "About Endpaper",
  // The badge row's labels. Each is a whole phrase on its own rather than a
  // fragment of one, so a translator is never asked to guess word order. The
  // values are not here: a version string, "MIT" and "GitHub" are names
  // rather than language, and a catalogue entry that is byte identical in every
  // language is a translation nobody can make.
  "about.versionLabel": "Version",
  "about.licenceLabel": "Licence",
  "about.sourceLabel": "Source",
  "about.support":
    "If you like Endpaper and want to support my work, buy me a coffee. It helps pay for the public server that lets two copies of Endpaper reach each other. All features are free either way.",
  "about.kofiAlt": "Support Endpaper on Ko-fi",

  // ── Saved views ─────────────────────────────────────────────────────────
  "saved.saveThisView": "Save this view",
  "saved.nameLabel": "Name for this view",
  "saved.namePlaceholder": "Unread in the loft",
  "saved.forget": "Forget {name}",

  // ── Trash ───────────────────────────────────────────────────────────────
  "nav.trash": "Trash",
  "trash.title": "Trash",
  "trash.explain":
    "Deleted books wait here until you empty it. Nothing is removed on its own.",
  "trash.empty": "The trash is empty",
  "trash.emptyHint": "Books you delete land here, with everything on them.",
  "trash.deletedOn": "Deleted {date}",
  "trash.restore": "Put back",
  "trash.restored": "Back on the shelf.",
  "trash.deleteForever": "Delete for good",
  "trash.deleteForeverConfirm":
    'Delete "{title}" for good? This one cannot be undone.',
  "trash.emptyAll": "Empty the trash",
  "trash.emptyAllConfirm":
    "Delete every book you added in the trash for good? Books other members added stay here. This cannot be undone.",
  // An admin's empty also destroys the Books nobody is recorded as adding.
  "trash.emptyAllConfirmAdmin":
    "Delete every book you added in the trash for good, and every one nobody is recorded as adding? Books other members added stay here. This cannot be undone.",
  "trash.emptied": "{count} books deleted for good.",
  "trash.notYours":
    "Added by another member, so only they can delete it for good.",
  "trash.noAdder":
    "Nobody is recorded as adding it, so only an admin can delete it for good.",
  "trash.movedCount": "{count} books moved to the trash.",
  "trash.open": "Open trash",

  // ── Wishlist ────────────────────────────────────────────────────────────
  "nav.wishlist": "Wishlist",
  "wishlist.title": "Wishlist",
  "wishlist.empty": "Nothing on the wishlist",
  "wishlist.emptyHint":
    "A book you want but do not own yet: mark it as want to read and not owned.",
  "wishlist.explain": "Books you want to read that are not on the shelf.",

  // ── Help ────────────────────────────────────────────────────────────────
  "help.title": "What is this?",
  "help.aboutSearch": "About searching for a book",
  "help.aboutEnrich": "About extra book details",

  "help.googleBooks.title": "Google Books lookup",
  "help.googleBooks.what":
    "Google Books fills in details a barcode does not carry: page count, language, categories, series and a description. It needs a free API key, which an admin sets up once for everyone here.",
  "help.googleBooks.notConfigured":
    "No key is set yet, so this is switched off. Here is how to get one.",
  "help.googleBooks.step1": "Create a project in the Google Cloud console.",
  "help.googleBooks.step2": "Enable the Books API for that project.",
  "help.googleBooks.step3": "Create an API key under Credentials.",
  "help.googleBooks.step4":
    "Paste it into Settings here, and switch the feature on.",
  "help.googleBooks.cost":
    "The Books API is free to use. A card is not required, and the daily allowance is far more than a home library will ever need.",
  "help.googleBooks.restrict":
    "The key is stored here and sent only from this server, so restricting it to the Books API is enough. It is never shown again once saved.",
  "help.googleBooks.toSettings": "Open Settings",
  "help.googleBooks.adminOnly":
    "Only an admin can save the key. If that is not you, send them this page.",

  "help.disabledSearch":
    "Search works without a key. A key adds descriptions and genres to the results.",
  "help.disabledEnrich":
    "Extra details work without a key. A key adds descriptions and genres.",

  // ── Masked fields ───────────────────────────────────────────────────────
  "field.show": "Show",
  "field.hide": "Hide",

  // ── Errors ──────────────────────────────────────────────────────────────
  "error.404.code": "Error 404",
  "error.404.title": "Nothing here",
  "error.404.message":
    "We could not find that page or book. It may have been removed from the catalog.",
  "error.403.code": "Error 403",
  "error.403.title": "Not allowed",
  "error.403.message":
    "Your account does not have access to that. If it should, ask whoever set up the library.",
  "error.500.code": "Error 500",
  "error.500.title": "Something broke",
  "error.500.message":
    "That is our fault, not yours. Reloading usually clears it.",
  "error.sessionEnded.code": "Error 401",
  "error.sessionEnded.title": "Your session ended",
  "error.sessionEnded.message":
    "The sign-in portal ended this session, and reloading did not bring it back. Sign in again to carry on.",
  "error.sessionEnded.action": "Sign in again",
  "error.unloaded.code": "Not loaded",
  "error.unloaded.title": "This screen did not load",
  "error.unloaded.message":
    "The connection dropped, or Endpaper was updated after this tab opened. Reloading fetches the current version.",
  "error.backToLibrary": "Back to the library",
  "error.reload": "Reload the page",

  // ── The published catalogue ─────────────────────────────────────────────
  //
  // Read by people with no account, so nothing here may assume the reader
  // knows what Endpaper is or who runs this library.
  "public.title": "Catalogue",
  "public.skipToContent": "Skip to the catalogue",
  "public.signIn": "Sign in",
  "public.setUpDevice": "Set up this device",
  "public.search": "Search this catalogue...",
  "public.onTheShelfNow": "On the shelf now",
  "public.searchLabel": "Search this catalogue",
  "public.resultCount": "{count} books",
  "public.resultCountOne": "1 book",
  "public.noResults": "Nothing found",
  "public.noResultsHint":
    "Try fewer words, a different spelling, or fewer filters.",
  "public.emptyHint": "This catalogue has nothing in it yet.",
  "public.loadMore": "Show more",
  "public.backToCatalogue": "Back to the catalogue",
  "public.closedTitle": "Nothing here",
  "public.closedHint": "This library does not publish its catalogue.",
  "public.newArrivals.link": "New on the shelf",
  "public.newArrivals.title": "New on the shelf",
  "public.newArrivals.nothing": "Nothing has been added yet.",
  "public.newArrivals.unpublished":
    "This library does not list its new titles.",
  "public.numbers.link": "The library in numbers",
  "public.numbers.title": "The library in numbers, {year}",
  "public.numbers.years": "Years",
  "public.numbers.noYear":
    "No year has ended yet that this library has figures for.",
  "public.numbers.nothing": "This year has no figures yet.",
  "public.numbers.unpublished": "This library does not publish its figures.",
  "public.numbers.atLeast": "at least {value}",
  "public.numbers.fewerThan": "fewer than {value}",
  "public.numbers.partialHint":
    "A figure marked at least was not counted for the whole year.",
  "public.numbers.loans": "Loans",
  "public.numbers.renewals": "Renewals",
  "public.numbers.activeUsers": "Active users",
  "public.numbers.visits": "Visits",
  "public.numbers.inHouseUse": "In house use",
  "public.numbers.additions": "Items added",
  "public.numbers.withdrawals": "Items withdrawn",
  "public.numbers.stock": "Items held at the end of the year",
  "public.classifications": "Classification",
  "public.fact.isbn": "ISBN",
  "public.fact.publisher": "Publisher",
  "public.fact.year": "Year",
  "public.fact.language": "Language",
  "public.fact.pages": "Pages",
  "public.fact.format": "Format",
  "public.fact.series": "Series",
  "public.fact.location": "Location",
  "public.fact.callNumber": "Call number",
  "public.availability.on_shelf": "On the shelf",
  "public.availability.on_loan": "On loan",
  "public.availability.not_for_loan": "Not for loan",
  "public.request.ask": "Ask for it at the desk",
  "public.request.joinQueue": "Join the queue",
  "public.request.asked":
    "Asked for. It will be put aside for you at the desk.",
  "public.request.askedReadingRoom":
    "Asked for. A copy will be put aside for you at the desk, to read in the reading room on the day it is collected.",
  "public.request.queued":
    "Every copy is out. You are number {position} in line, and a copy is put aside for you at the desk when one comes back.",
  "public.request.leftQueue": "You have left the queue.",
  "public.request.withdraw": "Withdraw the request",
  "public.request.withdrawn": "Withdrawn. The copy is back for others.",
  "public.request.withdrawnUnknown": "Your request is withdrawn.",
  "public.request.refused.card_expired":
    "Your library card has expired. Please see the desk.",
  "public.request.refused.fee_blocked":
    "There are fees to settle on your card. Please see the desk.",
  "public.request.refused.patron_blocked":
    "Your card is blocked from borrowing. Please see the desk.",
  "public.request.refused.request_limit":
    "You have reached your limit of open requests. Please see the desk.",
  "public.request.refused.already_requested":
    "You have already asked for this title.",
  "public.request.refused.already_has_it": "You have this title out already.",
  "public.request.refused.not_holdable":
    "This title is not lent, so it cannot be asked for.",
  "public.request.refused.no_copy_in":
    "No copy of this title can be put aside just now.",
  "public.request.refused.other":
    "The request did not go through. Please try again.",
  "public.list.add": "Add to my list",
  "public.list.added": "On your list.",
  "public.list.remove": "Remove from my list",
  "public.list.removed": "Removed from your list.",
  "public.list.refused.list_full":
    "Your list is full. Remove a title to keep another.",
  "public.list.refused.other": "Your list did not change. Please try again.",
  "public.report.open": "Report a problem with this record",
  "public.report.label": "What is wrong with this record?",
  "public.report.send": "Send",
  "public.report.thanks": "Thank you, the library has been told.",
  "public.report.failed": "The report did not go through. Please try again.",
  "origin.label": "Record source",
  "origin.unknown": "Unknown",
  "origin.manual": "Typed by hand",
  "origin.record_set": "A vendor's record set",
  "origin.file": "Read from the book's file",
  "origin.csv_import": "Reading history import",
  "origin.marc_import": "MARC import",
  "origin.opds_import": "Library server import",
  "origin.calibre_import": "Calibre library import",
  "origin.store_import": "Store or device import",
  "origin.typed_catalogue": "A catalogue this library added",
  "origin.typed_catalogue_removed":
    "A catalogue this library added and has since removed",
  "origin.modified.label": "Changed here",
  "origin.modified.yes": "Yes, since it arrived",
  "origin.modified.no": "No",

  // The provider list. Catalogue names are proper nouns and stay as they are in
  // both catalogues; only the sentences around them are translated.
  "providers.title": "Where book details come from",
  "providers.hint":
    "These are the catalogues this library asks about a book. Turn one off and it is not asked at all. The order is the order they are asked in, and it does not change which catalogue is believed when two disagree about the same field.",
  "providers.costHint":
    "Searching by title asks every catalogue that is on at the same time, so one more costs nothing unless it turns out to be the slowest. Scanning an ISBN asks the top two together and the rest one at a time, stopping at the first answer.",
  "providers.moveUp": "Move {name} up",
  "providers.moveDown": "Move {name} down",
  "providers.moved": "{name} moved to position {position} of {total}.",
  "providers.test": "Test",
  "providers.testLabel": "Test {name}",
  "providers.testing": "Testing",
  "providers.testFailed": "The test could not be run.",
  "providers.disposition.answered": "Answered: it holds ISBN {isbn}.",
  "providers.disposition.answered_nothing":
    "Replied, with no record for ISBN {isbn}.",
  "providers.disposition.refused":
    "Refused: it replied with an error when asked about ISBN {isbn}.",
  "providers.disposition.unreachable":
    "Unreachable: no reply in time when asked about ISBN {isbn}.",
  "providers.fork.bound": "Each request to it waits up to {timeout} seconds.",
  "providers.fork.edited": "Changed by this library.",
  "providers.fork.shipped": "As shipped: {timeout} seconds.",
  "providers.fork.noShipped": "This release ships no bound for it.",
  "providers.fork.measured":
    "Measured: nine lookups in ten answered within {p90} seconds.",
  "providers.fork.notMeasured": "Its lookup time was not measured.",
  "providers.fork.label": "Timeout for {name}, in seconds, at most {ceiling}",
  "providers.fork.save": "Set timeout",
  "providers.fork.saveLabel": "Set the timeout for {name}",
  "providers.fork.revert": "Back to shipped",
  "providers.fork.revertLabel": "Put {name} back on its shipped timeout",
  "providers.fork.failed": "The timeout could not be changed.",
  "providers.fork.notMeasuredList":
    "This list is no longer the one shipped, so the advice above about order and timing was not measured for it.",
  "providers.fork.reset": "Back to the measured default",
  "providers.fork.resetConfirm":
    "Go back to the shipped order and switches, and drop every timeout this library set? Picked catalogues stay as they are.",
  "providers.history.title": "Changes to this configuration",
  "providers.history.empty": "Nothing has been changed yet.",
  "providers.history.failed": "The history could not be loaded.",
  "providers.history.forked":
    "{actor} set the timeout of {name} to {after} seconds.",
  "providers.history.fork_edited":
    "{actor} changed the timeout of {name} from {before} to {after} seconds.",
  "providers.history.fork_reverted":
    "{actor} put {name} back on its shipped timeout.",
  "providers.history.list_reset":
    "{actor} went back to the measured default list.",
  "providers.history.plan_changed":
    "{actor} changed the order or the switches of the list.",
  "providers.history.picked": "{actor} picked {name}.",
  "providers.history.dropped": "{actor} dropped {name}.",
  "providers.history.added": "{actor} added the catalogue {name}.",
  "providers.history.removed": "{actor} removed the catalogue {name}.",
  "providers.history.enabled": "{actor} switched {name} on.",
  "providers.history.disabled": "{actor} switched {name} off.",
  "providers.history.restored":
    "{actor} restored the catalogue configuration from a backup.",
  "providers.history.unknown":
    "{actor} made a change this version cannot describe.",
  "registry.title": "More catalogues",
  "registry.hint":
    "National and union catalogues this release ships, each checked answering on the date shown. A picked one is asked last: when a book is looked up by its ISBN and no other catalogue answered.",
  "registry.aged":
    "This list was checked on {date} and is due for a recheck, so an entry may no longer answer.",
  "registry.evidence": "{country}, {host}. Checked on {date}: {answer}",
  "catalogues.added.title": "Catalogues added by address",
  "catalogues.added.hint":
    "A catalogue this release does not ship, typed in by its address. It is asked only when a book is looked up by its ISBN, and only at a public internet address.",
  "catalogues.added.empty": "No catalogue has been added.",
  "catalogues.added.failed": "The added catalogues could not be loaded.",
  "catalogues.added.summary": "{protocol} at {address}. Added on {date}.",
  "catalogues.added.remove": "Remove",
  "catalogues.added.removeLabel": "Remove {name}",
  "catalogues.added.removeConfirm":
    "Remove {name}? It is no longer asked, and the change history keeps its settings.",
  "catalogues.added.addTitle": "Add a catalogue",
  "catalogues.added.label": "Name",
  "catalogues.added.address": "Address",
  "catalogues.added.protocol": "Protocol",
  "catalogues.added.reader": "Record format",
  "catalogues.added.reader.marc_plain": "MARC 21",
  "catalogues.added.reader.marc_gnd": "MARC 21 with GND authority links",
  "catalogues.added.reader.dublin_core_bare": "Dublin Core",
  "catalogues.added.reader.unimarc": "UNIMARC",
  "catalogues.added.isbnIndex": "ISBN index",
  "catalogues.added.timeout": "Timeout in seconds",
  "catalogues.added.lookupRecords": "Records read from one answer",
  "catalogues.added.retriesAsIsbn10":
    "Ask again with the ten digit ISBN when the thirteen digit one finds nothing",
  "catalogues.added.sruVersion": "SRU version",
  "catalogues.added.queryLanguage": "Query language",
  "catalogues.added.recordSchema": "Record schema",
  "catalogues.added.recordCharset": "Character set",
  "catalogues.added.add": "Add catalogue",
  "catalogues.added.adding": "Checking the address...",
  "catalogues.added.addFailed": "The catalogue could not be added.",
  "catalogues.added.refused.unparseable":
    "That address does not read as one host.",
  "catalogues.added.refused.scheme":
    "A catalogue address starts with http:// or https://.",
  "catalogues.added.refused.credentials":
    "A catalogue address carries no user name or password.",
  "catalogues.added.refused.query":
    "A catalogue address carries no query or fragment; the ISBN index says what to ask.",
  "catalogues.added.refused.port":
    "That port is not one this server connects to: 80, 443, 210, or 1024 and above.",
  "catalogues.added.refused.z3950_unmeasured":
    "This build does not offer Z39.50 catalogues added by address yet.",
  "catalogues.added.refused.not_public":
    "That host answers at an address this server will not connect to. Every address it answers at must be a public internet address.",
  "catalogues.added.refused.unresolvable": "Nobody answers for that host name.",
  "catalogues.added.refused.row":
    "These settings do not make a catalogue this server can ask. Check the ISBN index, the SRU version and the record schema.",
  "catalogues.added.refused.other": "The server refused these settings.",
  "providers.name.open_library": "Open Library",
  "providers.name.google_books": "Google Books",
  "providers.name.dnb": "German National Library",
  "providers.name.k10plus": "K10plus",
  "providers.name.oenb": "Austrian National Library",
  "providers.name.nlg": "National Library of Greece",
  "providers.name.nkp": "Czech National Library",
  "providers.name.bne": "Spanish National Library",
  "providers.name.bna": "Argentine National Library",
  "providers.name.bnu": "Uruguayan National Library",
  "providers.name.bn_pl": "Polish National Library",
  "providers.name.libris": "LIBRIS",
  "providers.name.kb_dk": "Royal Danish Library",
  "providers.name.bibsys": "BIBSYS",
  "providers.name.melinda": "Melinda",
  "providers.name.sbn": "Italian National Library Service",
  "providers.name.porbase": "PORBASE",
  "providers.name.oszk": "National Széchényi Library",
  "providers.name.snk": "Slovak National Library",
  "providers.name.nls": "National Library of Scotland",
  "providers.name.nli": "National Library of Israel",
  "providers.name.csic": "CSIC Library Network",
  "providers.name.bnf": "National Library of France",
  "providers.name.loc": "Library of Congress",
  "providers.status.needsKey":
    "Needs an API key or a catalogue login. Add one below, or it cannot answer.",
  "providers.status.switchedOffBelow":
    "A key is stored, but this catalogue is switched off in its own card below.",
  "providers.status.searchOnly":
    "Answers title searches only, so its position does not affect scanning.",
  "providers.status.lookupOnly":
    "Answers scans only, so its position does not affect a title search.",
  "providers.status.askedFirst":
    "Asked on every scan, with the others at the top of this list.",
  "providers.status.askedAfter":
    "Asked only when the ones above it find nothing.",
  // The third thing a row can be, beside on and off: asked, at the position it
  // holds, for some books and not others. The groups are printed as the ISBN
  // itself carries them, because that is the one form a reader can check
  // against the barcode in front of them.
  "providers.status.regional":
    "Asked only when the ones above it find nothing, and only for ISBNs beginning {groups}.",
  // The one combination the single line statuses could not express. A catalogue
  // may be lookup only and regional at once: the Czech National Library is
  // exactly that shape, and it is the source this ticket came closest to giving
  // a remit.
  "providers.status.lookupOnlyRegional":
    "Answers scans only, and only for ISBNs beginning {groups}, so its position does not affect a title search.",
  "providers.status.off": "Off. This catalogue is never asked.",
  // **Its own line rather than a value `statusOf` can return.** Slow co-occurs
  // with almost everything above it: a slow catalogue can also need a key, be
  // promoted, or have a regional remit. A chain returning one line per row would
  // have to swallow one of those or never fire, which is the defect
  // `lib/providerStatus.ts` records having shipped once already.
  "providers.slow":
    "Too slow for a quick search. Asked only when a reader searches harder.",
  // Shown only when a row carries it, so an install with no slow catalogue is
  // not given a paragraph about something it does not have.
  "providers.slowLegend":
    "A catalogue marked slow cannot answer a title search inside the deadline the quick search allows, so it is left out of that one and asked only when somebody asks for it. It answers a scan exactly as the others do.",
  // How each catalogue is asked, for a policy about which catalogues may
  // receive readers' queries. Protocol and schema names are technical terms and
  // stay as they are in both catalogues.
  "providers.how.sru": "SRU {version}",
  "providers.how.z3950": "Z39.50",
  "providers.how.bespoke": "Its own JSON API",
  "providers.how.schema": "Record schema: {schema}",
  "providers.how.noSchema": "No record schema named",
  "providers.how.encrypted": "Encrypted",
  "providers.how.unencrypted": "Not encrypted",
  "providers.how.apiKey": "Needs an API key",
  "providers.how.login": "Needs a login",
  "providers.how.supplies": "Supplies {schemes}",
  "providers.scheme.ddc": "Dewey",
  "providers.scheme.lcc": "Library of Congress Classification",
  "providers.scheme.gnd": "GND",
  "providers.scheme.lcsh": "Library of Congress Subject Headings",
  "providers.confirm.lastSupplier":
    "Of the catalogues that can answer, only {name} supplies {schemes}. Books looked up from now on will not get them. Switch it off?",
  "providers.confirm.allOff":
    "After this, no catalogue that can answer is left switched on, so looking up a book will find nothing and every book is catalogued by hand. Switch it off?",
  // ── Highlights: marked on a reading device, imported from KOReader ──────
  "highlights.title": "Highlights",
  "highlights.private": "Only visible to me",
  "highlights.shared": "Shared",
  "highlights.share": "Share",
  "highlights.unshare": "Stop sharing",
  "highlights.tooLongToShare": "Too long to share",
  "highlights.deleteConfirm":
    "Delete this highlight? A later import will not bring it back.",
  "highlights.outcomeLeftDeleted": "Left out as deleted here: {count}.",
  "highlights.importTitle": "KOReader highlights",
  "highlights.importIntro":
    "Pick the metadata files KOReader keeps beside each book, such as metadata.epub.lua in the book's .sdr folder. Each one is matched to the book holding the same file, by the fingerprint KOReader records. Highlights arrive private, and you share them from the book page. Running it again updates the highlights you changed and adds new ones. A highlight you delete in KOReader is not deleted here, and one you delete on the book page stays deleted.",
  "highlights.importChoose": "Choose metadata files",
  "highlights.importReading": "Reading and importing...",
  "highlights.outcomeImported":
    "New: {created}. Updated: {updated}. Unchanged: {unchanged}.",
  "highlights.outcomeOversized":
    "Left out as too long, or as holding a character that cannot be stored: {count}.",
  "highlights.outcomeUnmatched":
    "No book you can see holds this file. Add the file from the scan page, then import again.",
  "highlights.outcomeAmbiguous":
    "More than one book holds this file, so nothing was imported.",
  "highlights.outcomeUnreadable": "Not a KOReader metadata file.",
  "highlights.outcomeTooLarge": "Too large to read.",
  "highlights.outcomeNoFingerprint":
    "It records no fingerprint of its book, so it cannot be matched.",
  "highlights.outcomeEmpty": "It holds no highlights.",
  "highlights.outcomeFailed": "The import of this file failed.",
  "harvest.title": "Harvest another catalogue",
  "harvest.explain":
    "Reads the records of another library system over OAI-PMH into this catalogue. A harvested book belongs to nobody and is always public, and its subject headings arrive unconfirmed, as suggestions.",
  "harvest.switchLabel": "Harvest from the repository below",
  "harvest.switchHint":
    "Turning it off stops the next harvest. Books already harvested stay.",
  "harvest.needsAddress": "Enter the repository address below first.",
  "harvest.addressLabel": "Repository address",
  "harvest.addressHint":
    "This is the one setting that makes the server connect to an address somebody typed. It may be on your own network, over http or https, with no username, password, query or fragment.",
  "harvest.addressSave": "Save address",
  "libraryCard.title": "Library cards",
  "libraryCard.explain":
    "A card carries the library's name, the patron's name and the card number as a barcode, and nothing else about the patron. Cards are printed from the patron register.",
  "libraryCard.validUntil": "Print the registration's end date",
  "libraryCard.validUntilHint":
    "Only on the cards of patrons registered until a date. A card is kept past a renewal, and a printed date then reads as lapsed.",
  "patronLifecycle.title": "Lapsed patrons",
  "patronLifecycle.explain":
    "A patron with no loan, no sign in and no enrolment for so many months is locked, then anonymised, then deleted. A patron with a loan out or a fee owing, their own or a child's they answer for, is skipped until it is settled.",
  "patronLifecycle.enabled": "Lock, anonymise and delete lapsed patrons",
  "patronLifecycle.enabledHint":
    "Off until switched on. Once on, the next hourly run deletes every patron already past the last stage.",
  "patronLifecycle.lock": "Lock after (months)",
  "patronLifecycle.anonymise": "Anonymise after (months)",
  "patronLifecycle.delete": "Delete after (months)",
  "patronLifecycle.save": "Save months",
  "patronLifecycle.confirmCounts":
    "Patrons it takes over the next hours: {lock} locked, {anonymise} anonymised, {delete} deleted. A deletion cannot be undone.",
  "patronLifecycle.confirm": "Switch on",
  "patronLifecycle.confirmMonths": "Confirm and save months",
  "patronLifecycle.lockedOn":
    "Locked on {date} after a long time unused: their sign in is refused.",
  "patronLifecycle.anonymisedOn":
    "Anonymised on {date} after a long time unused; deleted at the last stage.",
  "patronLifecycle.unlock": "Unlock",
  "patronLifecycle.couldNotUnlock": "Could not unlock this patron.",
  "libraryAddress.title": "Library web address",
  "libraryAddress.explain":
    "The address patrons reach this library at, such as https://library.example.org. A patron's invite mail and slip carry a link built from it. Left empty, they carry the code alone.",
  "libraryAddress.label": "Web address",
  "libraryAddress.hint":
    "An https address with no username, password, query or fragment.",
  "libraryAddress.save": "Save address",
  "lcp.title": "Readium LCP",
  "lcp.experimental":
    "Experimental: verified against the test profile only. Works with a Readium LCP server; not certified.",
  "lcp.explain":
    "The library's own License Server and Status Server, which issue and track a licence for each lent ebook. LCP stays off until every setting is filled.",
  "lcp.version": "Server version",
  "lcp.versionChoose": "Choose a version",
  "lcp.versionV1": "v1: a License Server beside a Status Server",
  "lcp.versionV2": "v2: one server answering both",
  "lcp.licenseServer": "License Server address",
  "lcp.statusServer": "Status Server address",
  "lcp.statusServerV2": "A v2 server answers status at its own address.",
  "lcp.addressHint":
    "An http or https address with no username, query or fragment. It may be on your own network. Over http the password travels unencrypted, so use https unless the server is on this machine or a network you trust.",
  "lcp.username": "Username",
  "lcp.password": "Password",
  "lcp.passwordStored":
    "A password is stored and never shown. Leave the field empty to keep it.",
  "lcp.passwordNone": "No password is stored.",
  "lcp.passwordPlaceholder": "Enter the password",
  "lcp.passwordShow": "Show the LCP password",
  "lcp.passwordHide": "Hide the LCP password",
  "lcp.passwordSave": "Save the password",
  "lcp.passwordRemove": "Remove the stored password",
  "lcp.provider": "Provider URI",
  "lcp.providerHint":
    "An absolute URI naming the library as the provider, such as https://library.example.org.",
  "lcp.save": "Save LCP settings",
  "lcp.configured": "Configured: every setting is filled.",
  "lcp.notConfigured":
    "Not configured: LCP stays off until every setting is filled.",
  "lcp.test": "Test the servers",
  "lcp.outcome.answered": "Every server answered.",
  "lcp.outcome.refused": "A server refused the username or password.",
  "lcp.outcome.unreachable": "A server could not be reached.",
  "lcp.outcome.unexpected": "A server answered something Endpaper cannot read.",
  "openathens.title": "OpenAthens",
  "openathens.experimental":
    "Experimental: verified against OpenAthens' documentation only, not against a live account.",
  "openathens.explain":
    "Lets patrons sign in to the databases your library licenses through OpenAthens with their library account. In OpenAthens, add an API connection and enter this callback address: {callback}",
  "openathens.privacy":
    "OpenAthens is told a code that stands for the patron, the same at every sign in, and the name of the patron's category. Never a name, a card number or an address. The code is computed with a key that stays here, so OpenAthens cannot turn it back into the patron.",
  "openathens.pseudonymKeyUnreadable":
    "The key the patrons' codes are computed with cannot be opened here, after a move without the encryption key. Saving an API key draws a new one, and every patron then reaches OpenAthens as a new account, losing what publishers keep for them. Restore the encryption key first if you can.",
  "openathens.connectionUri": "Connection URI",
  "openathens.connectionUriHint":
    "As OpenAthens shows it: https://login.openathens.net/api/v1/.../local-auth/session.",
  "openathens.connectionId": "Connection ID",
  "openathens.apiKey": "API key",
  "openathens.apiKeyStored":
    "An API key is stored and never shown. Leave the field empty to keep it.",
  "openathens.apiKeyNone": "No API key is stored.",
  "openathens.apiKeyPlaceholder": "Enter the API key",
  "openathens.apiKeyShow": "Show the OpenAthens API key",
  "openathens.apiKeyHide": "Hide the OpenAthens API key",
  "openathens.apiKeySave": "Save the API key",
  "openathens.apiKeyRemove": "Remove the stored API key",
  "openathens.save": "Save OpenAthens settings",
  "openathens.configured":
    "Configured: patrons can sign in through OpenAthens.",
  "openathens.notConfigured":
    "Not configured: OpenAthens stays off until every setting is filled.",
  "openathensSignIn.title": "Sign in to OpenAthens",
  "openathensSignIn.explain":
    "Sign in with your library account to reach the library's online resources.",
  "openathensSignIn.privacy":
    "OpenAthens is told a code that stands for you and your borrower category, never your name or card number.",
  "openathensSignIn.nothing":
    "There is nothing to sign in to here. Start again from the online resource you wanted.",
  "openathensSignIn.sending": "Taking you to OpenAthens…",
  "openathensSignIn.expired":
    "Your library card has expired. Ask the library to renew it.",
  "openathensSignIn.notOffered":
    "This library does not offer OpenAthens sign in.",
  "openathensSignIn.notSent":
    "OpenAthens did not take the sign in. Try again later, or ask the library.",
  "lcpPassphrase.title": "LCP passphrase",
  "lcpPassphrase.hint":
    "A reading app such as Thorium asks for this passphrase once for each protected ebook you borrow, and shows your hint beside the question. Only a fingerprint of it is stored, and anyone holding one of your licence files can test guesses against it, so choose one you use nowhere else.",
  "lcpPassphrase.passphrase": "Passphrase",
  "lcpPassphrase.hintField": "Hint",
  "lcpPassphrase.hintFieldHelp":
    "Shown when the app asks. It must not contain the passphrase.",
  "lcpPassphrase.set": "A passphrase is set. Its hint: {hint}",
  "lcpPassphrase.notSet":
    "No passphrase is set, so protected ebooks are not offered to your reading apps yet.",
  "lcpPassphrase.save": "Save passphrase",
  "lcpPassphrase.replace": "Replace passphrase",
  "lcpPassphrase.replaceNote":
    "A licence already issued keeps the passphrase it was issued with.",
  "lcpPassphrase.couldNotSave": "Could not save the passphrase.",
  "origin.oai_harvest": "OAI-PMH harvest",
  "harvestRun.title": "Harvest now",
  "harvestRun.explain":
    "Reads the repository above and shows what a harvest would add and fill in. Nothing is written until you confirm.",
  "harvestRun.setLabel": "Set (optional)",
  "harvestRun.setHint":
    "Harvest only this set, spelled as the repository names it. Leave it empty for the whole repository.",
  "harvestRun.read": "Read the repository",
  "harvestRun.reading": "Reading the repository...",
  "harvestRun.repository": "Repository: {name}",
  "harvestRun.previewTitle":
    "{seen} records read, {readable} this app can store.",
  "harvestRun.wouldAdd": "{count} are new here and will be added.",
  "harvestRun.deleted":
    "{count} records are marked deleted by the repository. No book is removed for them.",
  "harvestRun.headingsPreview":
    "The records listed below carry {count} headings and shelf notations. A harvest writes none of them. It suggests them on the books it creates from these records, and on books an earlier harvest created from the same records, for an admin to confirm or discard there. A book found by ISBN, or by author and title, gets no suggestions.",
  "harvestRun.addedBooks": "Show the books this harvest added",
  "harvestRun.readDublinCore":
    "Read as Dublin Core, because the repository offers no MARCXML this app can ask for. Dublin Core carries less: no headings or shelf notations, no series, and no roles for the people it names, so the books it adds are thinner.",
  "harvestRun.truncatedPreview":
    "The run stopped before the end of the repository, at a limit or because the repository was busy, so these counts cover only part of it. Once this is harvested, the next run can carry on from where it stopped.",
  "harvestRun.confirm": "Harvest {count} records",
  "harvestRun.importing": "Harvesting...",
  "harvestRun.resultHeadings":
    "Headings and shelf notations suggested, waiting on their books for an admin to confirm or discard: {count}.",
  "harvestRun.truncatedResult":
    "The harvest stopped before the end of the repository, at a limit or because the repository was busy. What was read is kept, and the next run can carry on from where this one stopped.",
  "harvestRun.off":
    "The harvester is off, or no repository address is stored. Turn it on and save the address above.",
  "harvestRun.running":
    "A harvest is already running. Wait until it finishes, then try again.",
  "harvestRun.lostRace":
    "Another change to the same books met this harvest, and nothing was harvested. Harvest again.",
  "harvestRun.resumable":
    "The harvest of {date} stopped before the end of the repository, after reading {count} records in that run. The next run can carry on from where it stopped.",
  "harvestRun.resumableSet":
    "It read the set {set}, and carrying on reads that set too.",
  "harvestRun.carryOn": "Carry on from where it stopped",
  "harvestRun.notResumable":
    "That run can no longer be carried on: the repository has been harvested since, or the run was not cut short. Nothing was harvested.",
  "harvestRun.repositoryChanged":
    "The stored repository is not the one this page read, and nothing was harvested. Read the repository again.",
  // ── The circulation desk ────────────────────────────────────────────────
  "desk.title": "Circulation desk",
  "desk.mode.return": "Return",
  "desk.mode.renew": "Renew",
  "desk.mode.checkout": "Check out",
  "desk.mode.lost": "Declare lost",
  "desk.mode.use": "Used here",
  "desk.lostTitle": "Declare the loan on {code} lost?",
  "desk.lostExplain":
    "The loan on this copy closes as lost and the copy leaves the shelf until it is found. Where fees are on, a patron's loan is charged the replacement the library sets; an admin can change the amount from the loan list or the patron's record instead.",
  "desk.code": "Accession number or ISBN",
  "desk.card": "Library card",
  "desk.cardHeld": "Card ending {last}",
  // Ticket 857: left empty, the patron's terms set the date.
  "desk.dueDate": "Due date, if not the usual one",
  // Ticket 852: every return dated to the last open day, or the day picked.
  "desk.bookDrop": "Book drop: date returns to an earlier day",
  "desk.returnedOn": "Returned on",
  "desk.bookDropFailed":
    "The book drop day could not be read, so returns are dated now.",
  "desk.cameraOn": "Use the camera",
  "desk.cameraOff": "Close the camera",
  "desk.done": "Done.",
  "desk.found": "Found. The copy is back on the shelf.",
  "desk.used": "Use recorded. The copy goes back on its shelf.",
  // No amount and no name: the desk screen faces the queue (ticket 844).
  "desk.refundDue": "A refund is due on it, from the patron's fees.",
  "desk.atHardDueDate": "Due at the hard due date of the patron's category.",
  "desk.held":
    "Put the copy aside for collection: held for {surname}, {initial}.",
  "desk.heldOneName": "Put the copy aside for collection: held for {surname}.",
  "desk.heldReadingRoom":
    "It is to be read in the reading room: lent for the day once collected.",
  "desk.requested":
    "Sent to an admin for approval. Once they approve, the copy is put aside for collection.",
  "desk.choose": "This code names several copies. Pick the one in hand.",
  "desk.pick": "This one",
  "desk.in": "On the shelf",
  "desk.reshelving": "Being reshelved",
  "desk.out": "Out",
  "desk.copyAlert": "Alert: {alert}",
  "desk.materials": "Goes with it: {materials}",
  "desk.overdue": "Overdue",
  "desk.failed": "The desk could not do that. Try again.",
  "desk.lendAnyway": "Lend it anyway",
  "desk.returnAndLend": "Return it and lend it now",
  "desk.askAnAdmin": "Ask an admin to lend past the loan limit.",
  "desk.refused.notOut": "This copy is not out.",
  "desk.refused.returnedOn":
    "A return can be dated today or up to 7 days back.",
  "desk.refused.bookDropWaiting":
    "The book drop day is still loading. Scan the copy again in a moment.",
  "desk.refused.dueDate":
    "That due date cannot be given: it is before today or past the hard due date of the patron's category, or the copy is lent for the day in the reading room.",
  "desk.refused.loanLimit":
    "This card holds as many loans as the loan rule allows.",
  "desk.refused.cardWithdrawn":
    "This card was replaced: keep it and ask for the current one.",
  "desk.refused.renewalsExhausted":
    "This loan has been renewed as often as the loan rule allows.",
  "desk.refused.tooSoon":
    "This loan may not be renewed yet: its loan rule allows a renewal only in the last days before it is due.",
  "desk.refused.readingRoom":
    "A reading room loan is for the day and is not renewed.",
  "desk.refused.claimedReturned":
    "This loan is claimed returned: withdraw the claim before renewing it.",
  "desk.refused.wanted":
    "Somebody is waiting for this title, so this loan cannot be renewed.",
  "desk.refused.noLoanPeriod":
    "The loan rule sets no loan period, so there is nothing to renew.",
  "desk.refused.notLendable": "This copy is not for loan.",
  "desk.refused.damaged":
    "This copy is marked damaged. Look it over, and lend it anyway if it can go out.",
  "desk.refused.reservedAtAStation":
    "This copy is on a reserved shelf and is not lent at a station.",
  "desk.refused.restricted":
    "This copy is on a restricted shelf and is not lent.",
  "desk.refused.approvalAtAStation":
    "This copy is lent only with an admin's approval and not at a station.",
  "desk.refused.digitalCopy": "A digital copy is not lent at the desk.",
  "desk.refused.alreadyOut":
    "This copy is still on loan. Return it before lending it again.",
  "desk.refused.heldForAnother": "This copy is set aside for another reader.",
  "desk.refused.waitedFor":
    "Another reader is waiting for this copy. Return it, and it is put aside for them.",
  "desk.refused.alreadyRequested":
    "A request to lend this copy is already waiting for an admin.",
  "desk.refused.notFound":
    "Nothing on the shelf carries that code, or no patron carries that card.",
  "desk.refused.unreadable":
    "That code is no accession number, ISBN or existing number a copy could carry.",
  "desk.refused.cardHere": "That is a library card.",
  "desk.refused.cardFirst": "Scan the card first.",
  "desk.refused.notYours": "You may renew only a loan made to you.",
  "desk.refused.renewedJustNow":
    "This loan was renewed a moment ago, so it was not renewed again.",
  "desk.refused.feesDue":
    "This card owes fees at the library's limit. Lend anyway only after asking about them.",
  "desk.refused.patronBlocked":
    "This card is blocked from borrowing. The patron's record says why.",
  "desk.fees.due": "Fees due",
  "desk.fees.open": "Pay fees",
  "desk.fees.panel": "Payment",
  "desk.fees.loading": "Loading the bill.",
  "desk.fees.failed": "The payment could not be taken. Try again.",
  "desk.fees.billFailed": "The bill could not be read. Try again.",
  "desk.fees.owed": "Owed: {amount}",
  "desk.fees.amount": "Amount paid",
  "desk.fees.method": "Paid by",
  "desk.fees.method.cash": "Cash",
  "desk.fees.method.card": "Card",
  "desk.fees.method.transfer": "Bank transfer",
  "desk.fees.method.other": "Other",
  "desk.fees.invalidAmount":
    "Type an amount above zero, with no more decimals than the currency has.",
  "desk.fees.pay": "Take payment",
  "desk.fees.cancel": "Cancel",
  // Ticket 825 phase 9: a phone or station holding a patron by a code off their record (Q137, Q347).
  "desk.hold.holding": "Holding the patron from their record until {time}.",
  "desk.hold.letGo": "Let go",
  "desk.hold.ended":
    "The hold has ended. Show a new code on the patron's record.",
  "desk.hold.refused":
    "This code was used, has run out, or was never made. Show a new one on the patron's record.",
  "desk.pickups": "Pickups",
  "desk.pickupsWaiting": "Pickups: {count} waiting",
  "pickups.title": "Pickups",
  "pickups.backToDesk": "Back to the desk",
  "pickups.tab.toFetch": "To fetch",
  "pickups.tab.onTheCounter": "On the counter",
  "pickups.tab.toPutBack": "To put back",
  "pickups.tab.toFill": "To fill",
  "pickups.tabCount": "{label} ({count})",
  "pickups.sort.label": "Order",
  "pickups.sort.shelf": "By shelf",
  "pickups.sort.surname": "By surname",
  "pickups.empty.toFetch": "Nothing to fetch.",
  "pickups.empty.onTheCounter": "Nothing waits on the counter.",
  "pickups.empty.toPutBack": "Nothing to put back.",
  "pickups.empty.toFill": "Nothing to fill.",
  "pickups.fillLoadFailed": "Could not load the titles to fill.",
  "pickups.inLineSince": "In line since {date}",
  "pickups.loadFailed": "Could not load the pickups.",
  "pickups.firstOf": "Showing the first {shown} of {total}.",
  "pickups.actionFailed": "That did not go through. Try again.",
  "pickups.beingFetched": "Being fetched",
  "pickups.noShelf": "No shelf recorded",
  "pickups.accession": "No. {accession}",
  "pickups.card": "Card {card}",
  "pickups.cardEnding": "Card ending {digits}",
  "pickups.readyUntil": "Ready until {date}",
  "pickups.requestedOn": "Asked for on {date}",
  "pickups.verb.fetch": "Fetch",
  "pickups.verb.ready": "Ready",
  "pickups.verb.notFound": "Not found",
  "pickups.verb.cancel": "Cancel",
  "pickups.verb.putBack": "Put back",
  "pickups.verb.fill": "Fill",
  "pickups.passedOn": "Not found. Another copy is in, and is now to fetch.",
  "pickups.nothingElseIn": "Not found, and no other copy is in.",
  "pickups.refused.notToFetch":
    "Somebody is fetching this copy already, or it is no longer to fetch.",
  "pickups.refused.notLive": "This pickup is already closed.",
  "pickups.refused.nothingToPutBack": "This copy has nothing to put back.",
  "pickups.refused.nothingIn": "No copy of this title is in any more.",
  // The print queue (ticket 825 phase 14): the roles a library's printers
  // share, in Settings, Devices, and the jobs a member prints by hand from the
  // fetch inbox.
  "print.role.pickupSlip": "Pickup slips",
  "print.role.spineLabel": "Spine labels",
  "print.role.itemLabel": "Item labels",
  "print.role.libraryCard": "Library cards",
  "print.role.overdueNotice": "Overdue notices",
  "print.queue.title": "Print queue",
  "print.queue.loadFailed": "Could not load the print queue.",
  "print.queue.markFailed": "Could not mark that job printed. Try again.",
  "print.queue.gone":
    "That job is no longer waiting: somebody printed it first, or nothing in it is left to print.",
  "print.queue.itemsOne": "One item",
  "print.queue.items": "{count} items",
  "print.queue.queuedAt": "Queued {date}, {time}",
  "print.queue.due": "Waiting for a printer",
  "print.queue.claimed": "A printer has taken it",
  "print.queue.waiting": "Held to print with others on one sheet",
  "print.queue.strandedOne": "One waiting, no printer online for {role}",
  "print.queue.stranded": "{count} waiting, no printer online for {role}",
  "print.queue.markPrinted": "Mark as printed",
  // The pickup slip (phase 15): its format and layout in Settings, Devices,
  // and the slips of the queue printed as one PDF.
  "print.slip.print": "Print slips",
  "print.slip.until": "Ready until",
  "print.slip.faceDown":
    "A printer that lays sheets face down puts the first at the bottom: turn the stack over before cutting.",
  "print.slip.printFailed": "Could not make the slips. Try again.",
  "print.slip.markPrinted": "Mark these slips printed",
  "print.slip.markFailed": "Could not mark the slips printed. Try again.",
  "print.notice.print": "Print letters",
  "print.notice.printFailed": "Could not make the letters. Try again.",
  "print.slip.oldestOnly":
    "Prints the oldest {max} of {total} slip jobs. Mark them printed, then print again for the rest.",
  "print.slip.format": "Slip format",
  "print.slip.layout": "Slip layout",
  "print.slip.automatic": "Queue a slip for every pickup filed",
  "print.slip.format.a4One": "A4, one slip a page",
  "print.slip.format.a4TwoAcross": "A4 cut once across, two A5 slips",
  "print.slip.format.a4TwoStrips": "A4 cut once lengthwise, two strips",
  "print.slip.format.a4FourStrips": "A4 cut into four long strips",
  "print.slip.format.a4Four": "A4 cut once each way, four A6 slips",
  "print.slip.format.a4Eight": "A4 cut into eight short strips",
  "print.slip.format.a5TwoStrips": "A5 cut once lengthwise, two strips",
  "print.slip.format.a5Four": "A5 cut once each way, four strips",
  "print.slip.format.roll80": "80 mm roll, one slip at a time",
  "print.slip.format.roll58": "58 mm roll, one slip at a time",
  "print.slip.layout.tail": "Tail: the patron at the bottom",
  "print.slip.layout.flag": "Flag: the surname turned along the tail",
  "print.slip.layout.bothEnds": "Both ends: the patron at the top as well",
  "print.slip.layout.card": "Card: the copy left, the patron right",
  "print.roles.title": "Print roles",
  "print.roles.hint":
    "Each role prints on one paper size or label stock. Give it to one printer or several; whichever takes a job first prints it.",
  "print.roles.loadFailed": "Could not load the print roles.",
  "print.roles.writeFailed": "Could not change that role.",
  "print.roles.cardHint":
    "Library cards print only on a station acting as an admin.",
  "print.roles.nothingWaiting": "Nothing waiting.",
  "print.roles.waiting": "{count} waiting.",
  "print.roles.waitingNoneOnline": "{count} waiting, no printer online.",
  "print.roles.layout": "{role} print on",
  "print.roles.layoutNone": "Not chosen yet",
  "print.automatic.title": "Printing without asking",
  "print.automatic.labels": "Queue labels when a copy is numbered",
  "print.automatic.labelsHint":
    "A spine label and an item label join the queue when a copy is given its accession number.",
  "print.automatic.card": "Queue a card when a card number is issued",
  "print.automatic.cardHint":
    "A library card joins the queue when a patron is given a new card number, at registration or as a replacement.",
  "print.automatic.notices":
    "Queue a letter for an overdue patron without email",
  "print.automatic.noticesHint":
    "A patron the overdue notice cannot reach by email gets a letter for a window envelope in the queue instead, for an admin to print. Only while Email to each patron is on, and only for a patron with a postal address on their record.",
  "print.roles.layOutFirst":
    "Choose what this role prints on before giving it a printer.",
  "print.roles.holder": "{printer} at {station}",
  "print.roles.offline": "Offline",
  "print.roles.letGoFor": "Take {role} from {printer}",
  "print.roles.noPrinter":
    "No printer on a joined station is loaded with this. Declare one on its device.",
  "print.roles.holderPick": "A printer for {role}",
  "print.roles.give": "Give the role",
  "print.roles.refused.wrongKind":
    "A pickup slip is laid out as a slip format, and every other role on a label stock.",
  "print.roles.refused.layoutNotOffered":
    "This slip format does not take that layout: a strip takes Tail, Flag or Both ends, and a wider slip takes Card.",
  "print.roles.refused.holdersDiffer":
    "A printer holding this role is loaded with something else. Move or remove it first.",
  "print.roles.refused.stockMismatch":
    "This printer is loaded with something other than what this role prints on.",
  "print.roles.timing.when": "{role} go to the printer",
  "print.roles.timing.atOnce": "At once",
  "print.roles.timing.batched": "In batches",
  "print.roles.timing.atOnceWastes":
    "At once prints one on a sheet of {count} places, and the rest of the sheet is wasted.",
  "print.roles.timing.sheets": "Sheets per batch",
  "print.roles.timing.waitOpen": "Minutes to wait while open",
  "print.roles.timing.waitClosed": "Hours to wait while closed",
  "print.roles.timing.save": "Save the timing of {role}",
  "scanModes.label": "What a scan does here",
  "scanModes.acquire": "Acquire",
  "scanModes.circulate": "Desk",
  "scanModes.maintain": "Maintain",
  "scanModes.hint.acquire": "Scanning adds to the catalogue.",
  "scanModes.hint.circulate": "Scanning lends and returns.",
  "scanModes.hint.maintain": "Scanning opens the record.",
  "scanModes.stocktake": "Stocktake",
  "scanModes.hint.stocktake": "Scanning checks what stands on a shelf.",
  "stocktake.title": "Stocktake",
  "stocktake.location": "Shelf to check",
  "stocktake.chooseLocation": "Choose a shelf",
  "stocktake.locations": "Locations",
  "stocktake.collections": "Collections",
  "stocktake.unnamedCollection": "Collection (no longer shown)",
  "stocktake.collectionNamed": "{name} (collection)",
  "stocktake.markedReserved": "{name} (not for loan)",
  "stocktake.markedRestricted": "{name} (admins only)",
  "stocktake.markedBoth": "{name} (not for loan, admins only)",
  "stocktake.noLocations":
    "No copy has a shelf or a collection yet, so there is nothing to check.",
  "stocktake.start": "Start checking",
  "stocktake.startFailed": "The stocktake could not be started. Try again.",
  "stocktake.carryOn": "Carry on checking",
  "stocktake.openEntry": "{location}, started {date}",
  "stocktake.checking": "Checking {location}",
  "stocktake.checked": "{location}, checked on {date}",
  "stocktake.loadFailed": "The stocktake could not be loaded.",
  "stocktake.scanned": "Scanned: {count}",
  "stocktake.waiting": "Not sent yet: {count}",
  "stocktake.sendFailed":
    "The last scans could not be sent. This device keeps them until they are.",
  "stocktake.refused.closed":
    "This walk was closed on another device. Scans not recorded: {count}.",
  "stocktake.refused.full":
    "This walk takes no more scans: it holds as many as one walk may. Scans not recorded: {count}. Close it, and check the rest of the shelf in a new walk.",
  "stocktake.refused.gone":
    "This walk no longer exists. Scans not recorded: {count}.",
  "stocktake.refused.refused":
    "The server refused these scans. Scans not recorded: {count}.",
  "stocktake.sendAgain": "Send them again",
  "stocktake.close": "Close and keep the result",
  "stocktake.closeFailed": "The stocktake could not be closed. Try again.",
  "stocktake.another": "Check another shelf",
  "stocktake.list.missing": "Missing: expected here and not seen",
  "stocktake.list.onLoan": "Not seen, and out on loan",
  "stocktake.list.unexpected": "Seen here, though shelved elsewhere",
  "stocktake.list.seenWhileOut":
    "Seen here, though recorded as on loan: a return never recorded",
  "stocktake.list.unknown": "Codes no copy in this catalogue carries",
  "stocktake.none": "None.",
  "stocktake.shelvedAt": "Shelved at {location}",
  "stocktake.noShelf": "No shelf recorded",
  "stocktake.fileHere": "File these here",
  "stocktake.fileWhich": "Tick the copies to file on {location}",
  "stocktake.fileWhichCollection":
    "Tick the copies to file in the collection {name}",
  "stocktake.fileTicked": "File the ticked copies here ({count})",
  "stocktake.matchedByIsbn":
    "Matched by its ISBN alone: this may be another copy of the title.",
  "stocktake.fileFailed": "These could not be filed here. Try again.",
  "stocktake.foundBySearch": "Found by search",
  "stocktake.markedLost": "Marked lost",
  "stocktake.foundAgain": "Back on the shelf",
  "stocktake.returnNow.action": "Return it now",
  "stocktake.returnNow.done": "Returned",
  "stocktake.returnNow.held":
    "Returned and put aside for a hold: take it to Pickups",
  "stocktake.returnNow.byIsbn": "Matched by ISBN, check the label",
  "stocktake.returnNow.failed": "The return was not recorded.",
  "stocktake.search.title": "Find a copy without a code",
  "stocktake.search.label":
    "A copy without a code: its title, author, ISBN or contents note",
  "stocktake.search.submit": "Search",
  "stocktake.search.failed": "The search failed. Try again.",
  "stocktake.search.none": "No owned copy matches.",
  "stocktake.search.number": "Number {number}",
  "stocktake.search.unnumbered": "No number yet: choosing it gives one",
  "stocktake.search.oldNumber": "Old number {number}",
  "stocktake.search.choose": "Choose",
  "stocktake.search.ticked": "Ticked as seen here",
  "stocktake.search.tickFailed": "This copy could not be ticked. Try again.",
  "scan.labelInAcquisition":
    "That is a label: this copy is already in the catalogue, so it is not looked up again.",
  "scan.openInMaintenance": "Open it in maintenance",
  "maintain.title": "Maintenance",
  "maintain.tab.correct": "Correct",
  "maintain.open": "Open the record",
  "maintain.notFound": "Not in this catalogue.",
  "maintain.lookUpInstead": "Look this ISBN up to add it",
  "maintain.choose": "This code names several copies. Pick the one to correct.",
  "maintain.failed": "The record could not be opened. Try again.",
  "maintain.reports.title": "Reported by patrons",
  "maintain.reports.done": "Done",
  "maintain.reports.failed": "The reports could not be loaded.",
  "maintain.reports.doneFailed":
    "The report could not be marked done. Try again.",
  "maintain.suggestions.title": "Suggested for purchase",
  "maintain.suggestions.failed": "The suggestions could not be loaded.",
  "maintain.suggestions.decideFailed":
    "The suggestion could not be decided. Try again.",
  "maintain.suggestions.accept": "Accept",
  "maintain.suggestions.order": "Ordered",
  "maintain.suggestions.decline": "Decline",
  "maintain.suggestions.accepted": "Accepted",
  "maintain.backToScanning": "Back to scanning",
  "maintain.thisCopy": "This copy",
  "maintain.markDamaged": "Mark damaged",
  "maintain.markWithdrawn": "Withdraw",
  "maintain.reinstate": "Put back on the shelf",
  "maintain.returnFirst":
    "This copy is out on loan. Return it before withdrawing it.",
  "maintain.refused.onLoan":
    "This copy is out on loan, so it was not withdrawn. Return it first.",
  "maintain.refused.withdrawn":
    "This copy is withdrawn and is not lent. Put it back on the shelf first.",
  "settings.circulation.title": "Circulation desk",
  "settings.circulation.period": "Loan period in days (blank for no due date)",
  "settings.circulation.renewals": "Renewals allowed",
  "settings.circulation.renewWait":
    "Renewal opens this many days before the due date (blank for any time)",
  "settings.circulation.hardDue":
    "Hard due date: the desk and renewals shorten a due date to the last open day on or before this date (blank for none)",
  "settings.circulation.autoRenews":
    "Renew loans by themselves the day before they are due, where nothing refuses it",
  "settings.circulation.hardDuePassed":
    "This date has passed: it shortens no new loan, and a loan due by it renews no further.",
  "settings.circulation.limit":
    "Loans one patron may hold (blank for no limit)",
  "settings.circulation.requestLimit":
    "Requests one patron may have open (blank for no limit)",
  "settings.circulation.overdueBlock":
    "Overdue loans that block a patron from borrowing (blank for no block)",
  "settings.circulation.suspendRate":
    "Days of suspension from borrowing for each day a loan comes back late (blank for overdue fees instead)",
  "settings.circulation.suspendCap":
    "Most days one late return suspends (needed with the days above)",
  "settings.circulation.suspendsInstead":
    "A late return under these terms suspends borrowing and is charged no overdue fee.",
  "settings.circulation.saveRule": "Save the loan rule",
  "settings.circulation.keptForever": "Returned loans are kept for ever.",
  "settings.circulation.keptFor": "Returned loans are kept for {days} days.",
  // A whole phrase for one, as `public.resultCountOne`: no plural engine here.
  "settings.circulation.keptForOne": "Returned loans are kept for 1 day.",
  "settings.circulation.byDefault": "That is this mode's default.",
  "settings.circulation.notYetConfirmed":
    "Nothing is deleted until a period has been applied here.",
  "settings.circulation.notScheduled":
    "The hourly overdue reminder is off on this server, so nothing deletes them on a schedule. Delete them by hand below, or from a scheduled job.",
  "settings.circulation.keepForever": "Keep every returned loan",
  "settings.circulation.days": "Days to keep a returned loan",
  "settings.circulation.saveRetention": "Save the retention period",
  "settings.circulation.confirmCount":
    "Returned loans this period deletes: {count}. This cannot be undone.",
  "settings.circulation.confirm": "Apply this period",
  "settings.circulation.failed": "The circulation settings could not be saved.",
  "settings.circulation.pruneNow": "Delete expired loans now",
  "settings.circulation.pruned": "Returned loans deleted: {count}",
  "settings.loanTerms.title": "Loan terms per category",
  "settings.loanTerms.explain":
    "A patron category borrows under the circulation desk's loan rule unless it has terms of its own. Its own terms start as a copy of that rule, and changing the rule later leaves them as they are.",
  "settings.loanTerms.none":
    "No patron categories yet. Add them under Library, in the fees card.",
  "settings.loanTerms.members": "Category members and admins borrow under",
  "settings.loanTerms.own": "Its own terms",
  "settings.loanTerms.default": "The default terms",
  "settings.loanTerms.optIn": "Give it its own terms",
  "settings.loanTerms.edit": "Change its terms",
  "settings.loanTerms.save": "Save its terms",
  "settings.loanTerms.clear": "Return to the default",
  "settings.loanTerms.categoryGone":
    "That category no longer exists. Reload the page for the current list.",
  "settings.loanTerms.unreadable":
    "Each box takes a whole number, the renewals from 0 and the others from 1.",
  "settings.loanTerms.changedMeanwhile":
    "These terms were changed meanwhile and have been read again. Check them and save once more.",
  "settings.shelfTerms.title": "Loan terms per collection",
  "settings.shelfTerms.order":
    "A loan follows the first of these that has terms set: the borrower's category on the copy's collection, the collection for every borrower, the borrower's category, the default. A collection sets the loan period and renewals only; the limits stay with the category.",
  "settings.shelfTerms.none":
    "No collections yet. Every copy borrows under its borrower's category or the default.",
  "settings.shelfTerms.key": "{collection}, {who}",
  "settings.shelfTerms.days": "{days} days, renewals: {renewals}",
  // A whole phrase for one, as `settings.circulation.keptForOne`.
  "settings.shelfTerms.oneDay": "1 day, renewals: {renewals}",
  "settings.shelfTerms.noDueDate": "No due date, renewals: {renewals}",
  "settings.shelfTerms.fallsBack": "From {source}: {terms}",
  "settings.shelfTerms.collection": "Collection",
  "settings.shelfTerms.everyBorrower": "Every borrower",
  "settings.shelfTerms.unreadable":
    "These terms could not be read. The collection may have been removed; reload the page.",
  "settings.shelfTerms.from.builtIn": "the built in terms",
  "settings.shelfTerms.from.default": "the default terms",
  "settings.shelfTerms.from.category": "the terms of {category}",
  "settings.shelfTerms.from.collection": "the terms of {collection}",
  "settings.shelfTerms.clear": "Clear its own terms",
  "settings.circulationStatistics.title": "Loan statistics",
  "settings.circulationStatistics.intro":
    "What loans leave behind once retention or a purge deletes them: counts per month and per copy, with no borrower and no day. A loan is counted only once it is deleted, so recent years are partial, and a private copy's loans are not counted.",
  "settings.circulationStatistics.empty":
    "Nothing counted yet. A loan is counted when retention or a purge deletes it.",
  "settings.circulationStatistics.year": "Year",
  "settings.circulationStatistics.byMonth": "By month",
  "settings.circulationStatistics.byItem": "Most loaned copies",
  "settings.circulationStatistics.month": "Month",
  "settings.circulationStatistics.item": "Copy",
  "settings.circulationStatistics.issued": "Loans",
  "settings.circulationStatistics.renewed": "Renewals",
  "settings.circulationStatistics.returnedLate": "Returned late",
  "settings.circulationStatistics.untitledItem": "An unnamed copy (#{id})",
  "settings.circulationStatistics.failed":
    "The loan statistics could not be loaded.",
  "staffLog.title": "Staff action log",
  "staffLog.intro":
    "Who registered or changed a patron's record or closed their account, who took back, renewed or redated a loan, and who changed a setting, and when, kept for twelve months. Patrons and loans are named by number. A name, a contact detail, a card number and the library's own fields show that they changed, never their values; a setting shows its values only for the default loan rule and the retention period. Fees are in the fee log.",
  "staffLog.empty": "Nothing logged in the last twelve months.",
  "staffLog.failed": "The staff action log could not be loaded.",
  "staffLog.newer": "Newer",
  "staffLog.older": "Older",
  "staffLog.dueDateEdited":
    "{by} moved the due date of loan {loan} from {before} to {after}.",
  "staffLog.patronEdited":
    "{by} changed {field} of patron {patron} from {before} to {after}.",
  "staffLog.patronEditedWithheld":
    "{by} changed {field} of patron {patron}. The value is not kept.",
  "staffLog.patronErased": "{by} erased patron {patron}.",
  "staffLog.patronCreated": "{by} registered patron {patron}.",
  "staffLog.accountClosed": "{by} closed the account of patron {patron}.",
  "staffLog.loanReturned": "{by} took back loan {loan}.",
  "staffLog.loanRenewed":
    "{by} renewed loan {loan}, moving its due date from {before} to {after}.",
  "staffLog.settingChanged":
    "{by} changed the setting {field} from {before} to {after}.",
  "staffLog.settingNamed":
    "{by} changed the setting {field}. The value is not kept.",
  "staffLog.settingsRequest": "{by} changed settings by {field}.",
  "staffLog.unknown": "{by} did something this version cannot show.",
  "staffLog.removedAccount": "A removed account",
  "staffLog.nothing": "nothing",
  "staffLog.on": "on",
  "staffLog.off": "off",
  "staffLog.forEver": "for ever",
  // ── First run: household or library ─────────────────────────────────────
  "firstRun.title": "Set up this installation",
  "firstRun.intro":
    "Choose once how this installation is used. Every choice can be changed later in Settings.",
  "firstRun.household": "Household",
  "firstRun.householdHint":
    "The books of a home, shared with family and friends.",
  "firstRun.library": "Library",
  "firstRun.libraryHint":
    "A collection catalogued for readers and lent to card holders.",
  "firstRun.kindTitle": "What kind of library?",
  "firstRun.kind.public": "Public library",
  "firstRun.kind.publicHint": "Its catalogue is online for anyone.",
  "firstRun.kind.school": "School or institution",
  "firstRun.kind.schoolHint":
    "Lends to its own members, and the catalogue stays inside.",
  "firstRun.kind.archive": "Archive",
  "firstRun.kind.archiveHint": "A reading room: nothing is lent.",
  "firstRun.kind.private": "Private collection",
  "firstRun.kind.privateHint":
    "Lends to a few trusted borrowers, with no online catalogue.",
  "firstRun.optionsTitle": "Options",
  "firstRun.optionsHint":
    "Filled in by the kind of library. Each one can be changed before Done, and later on its own screen.",
  "firstRun.option.public_catalogue_enabled": "Catalogue online",
  "firstRun.option.public_catalogue_enabledHint":
    "Anyone can search the catalogue without an account.",
  "firstRun.option.public_availability_enabled": "Show on shelf or on loan",
  "firstRun.option.public_availability_enabledHint":
    "The online catalogue says whether a copy is in.",
  "firstRun.option.public_catalogue_indexing_enabled":
    "Let search engines index it",
  "firstRun.option.public_catalogue_indexing_enabledHint":
    "A page a search engine has indexed cannot be taken back.",
  "firstRun.option.overdue_patron_mail_enabled": "Remind card holders by mail",
  "firstRun.option.overdue_patron_mail_enabledHint":
    "A borrower with an overdue loan is sent a reminder.",
  "firstRun.publishTitle": "Put the catalogue online?",
  "firstRun.publishBody":
    "Anyone on the internet can then search this library's catalogue.",
  "firstRun.publishConfirm": "Put it online",
  "firstRun.householdTitle": "Run as a household?",
  "firstRun.householdBody":
    "The online catalogue goes offline and card holders can no longer sign in. Nothing is deleted, so switching back restores it.",
  "firstRun.householdConfirm": "Run as a household",
  "firstRun.failed": "The choice could not be saved.",
  "settings.runSetup": "Run the setup again",
  // The patron validation door, in Settings, Your library. Admin only and
  // library mode only.
  "patronValidation.title": "Patron validation for EZproxy",
  "patronValidation.explain":
    "A proxy such as EZproxy can ask whether a patron's card number or username and password are valid, and learns yes or no and nothing more. An expired card answers no. Each EZproxy server that asks is a caller with its own secret.",
  "patronValidation.switch": "Answer EZproxy's checks",
  "patronValidation.switchHint":
    "Answers only over HTTPS and while patron accounts are offered. Off, the check address answers as if it did not exist.",
  "patronValidation.sip2Switch": "Answer SIP2 vendors",
  "patronValidation.sip2SwitchHint":
    "Answers only on the SIP2 port, which whoever runs the server sets up, and only while patron accounts are offered. Off, every SIP2 login is refused. Vendors log in as the callers below.",
  "patronValidation.none":
    "No caller yet: until one is added, every check is refused.",
  "patronValidation.added": "added {date}",
  "patronValidation.lastAsked": "last asked {date}",
  "patronValidation.neverAsked": "never asked",
  "patronValidation.remove": "Withdraw",
  "patronValidation.removeLabel": "Withdraw {name}",
  "patronValidation.removeConfirm":
    "Withdraw {name}? Its secret stops working at once.",
  "patronValidation.nameLabel": "New caller's name",
  "patronValidation.addButton": "Add caller",
  "patronValidation.shownOnce":
    "Copy the secret for {name} now: it is shown only this once. A lost secret is not recovered: withdraw the caller and add another.",
  "patronValidation.secret": "Secret",
  "patronValidation.userTxt": "Line for user.txt",
  "patronValidation.keepIp":
    "Keep ip=^i in the line: without the patron's address, one person typing wrong at the login page can use up the caller's whole minute.",
  "patronValidation.nameTaken": "Another caller already has that name.",
  "patronValidation.tooMany":
    "There are as many callers as there may be. Withdraw one to add another.",
  "patronValidation.couldNotLoad":
    "The patron validation settings could not be loaded.",
  "patronValidation.couldNotSave":
    "The patron validation settings could not be changed.",
  // The fees screen, in Settings, Your library. Admin only and
  // library mode only, so a household never reads any of it.
  "fees.title": "Overdue fees",
  "fees.explain":
    "Charge patrons for books returned late, by rules set here. A loan keeps the rule it was lent or last renewed under.",
  "fees.inForce": "Overdue fees are being charged.",
  "fees.notInForce": "No overdue fee is being charged.",
  "fees.enabled": "Charge overdue fees",
  "fees.enabledHint":
    "Needs a currency and the library's time zone, set with the library's name and hours. A loan already out when this is switched on is charged nothing until it is renewed.",
  "fees.currency": "Currency",
  "fees.currencyHint":
    "A three letter ISO 4217 code, such as EUR. It cannot be changed while a rule or the lending limit carries an amount.",
  "fees.blockAt": "Lending limit in {currency}",
  "fees.blockAtHint":
    "Unpaid fees at this amount or above stop a checkout at the desk until somebody confirms it. Empty for no limit.",
  "fees.blockAtNeedsCurrency":
    "Save a currency first: the lending limit and the lost copy charges are amounts in it.",
  "fees.lost.title": "Lost copies",
  "fees.lost.replacement": "Default replacement in {currency}",
  "fees.lost.replacementHint":
    "Charged for a lost copy with no purchase price in this currency. Empty charges none.",
  "fees.lost.processing": "Processing fee in {currency}",
  "fees.lost.processingHint":
    "Charged beside every replacement and never refunded. Empty for none.",
  "fees.lost.after": "Declare lost after this many days overdue",
  "fees.lost.afterHint":
    "A patron's loan this many days past due is declared lost and charged as above. Empty for never.",
  "fees.lost.unreadableDays":
    "Type a whole number of days from 1 to {max}, or leave it empty.",
  "fees.unreadableAmount":
    "This amount cannot be read. Use digits, {separator} before the decimals, and no more decimals than the currency has.",
  "fees.refused.settings":
    "These settings were refused. Check the currency code and the limit; fees switch on only with a currency, and once the library's time zone is saved with its name and hours.",
  "fees.refused.currencyInUse":
    "Rules, the lending limit or the charges for a lost copy carry amounts in the current currency. Remove them before changing it; to clear the limit, put the stored currency back first.",
  "fees.categories.title": "Patron categories",
  "fees.categories.explain":
    "A category decides which rules a patron is charged under, such as children or staff. Patrons see the terms they are charged, never the category's name.",
  "fees.categories.none":
    "No categories yet. Every patron is charged under the rules for every patron.",
  "fees.categories.patronsNone": "no patrons",
  "fees.categories.patronsOne": "1 patron",
  "fees.categories.patrons": "{count} patrons",
  "fees.categories.newLabel": "New category",
  "fees.categories.add": "Add",
  "fees.categories.rename": "Rename",
  "fees.categories.renameLabel": "New name for {name}",
  "fees.categories.retire": "Retire",
  "fees.categories.retireConfirm":
    "Retire {name}? Its rules stop applying, and it can no longer be given to a patron.",
  "fees.categories.inUseOne":
    "1 patron is in this category. Move them to another first; nothing was changed.",
  "fees.categories.inUse":
    "{count} patrons are in this category. Move them to another first; nothing was changed.",
  "fees.categories.nameTaken": "Another category already has this name.",
  "fees.categories.retired": "This category is retired.",
  "fees.categories.refused": "This name was refused. Use 1 to 40 characters.",
  "fees.categories.loanTerms": "Set each category's loan terms under Lending.",
  "fees.categories.forMembers":
    "Members and admins borrow under this category. Name another for them under Lending first; nothing was changed.",
  "fees.rules.title": "Rules",
  "fees.rules.explain":
    "Each cell is the rule for a patron category borrowing from a collection. A cell with no rule of its own is charged as the next one: the category's, then the collection's, then the rule for every patron.",
  "fees.rules.needsCurrency": "Save a currency before setting a rule.",
  "fees.rules.everyPatron": "Every patron",
  "fees.rules.everyCollection": "Every collection",
  "fees.rules.key": "{patrons}, {collection}",
  "fees.rules.free": "Free",
  "fees.rules.nothing": "Nothing charged",
  "fees.rules.fallsThrough": "As {key}",
  "fees.rules.perDay": "{amount} a day",
  "fees.rules.perWeek": "{amount} a week",
  "fees.rules.graceOne": "first day free",
  "fees.rules.grace": "first {count} days free",
  "fees.rules.cap": "at most {amount}",
  "fees.rules.skipClosed": "closed days not counted",
  "fees.rules.amount": "Amount in {currency}",
  "fees.rules.per": "Charged",
  "fees.rules.day": "per late day",
  "fees.rules.week": "per started late week",
  "fees.rules.graceDays": "Free late days",
  "fees.rules.capLabel": "At most per loan, in {currency}",
  "fees.rules.capNone": "No cap",
  "fees.rules.skipClosedDays": "Do not count days the library is closed",
  "fees.rules.freeOrRemove":
    "Make free stops the lookup at this cell, so it is free even where the next rule charges. Remove takes its rule away, so the cell is charged as the next one.",
  "fees.rules.save": "Save rule",
  "fees.rules.makeFree": "Make free",
  "fees.rules.remove": "Remove",
  "fees.rules.unreadable.amount":
    "The amount cannot be read. Use digits, {separator} before the decimals, and no more decimals than the currency has.",
  "fees.rules.unreadable.grace": "Free late days are a whole number, 0 to 30.",
  "fees.rules.unreadable.cap":
    "The cap cannot be read. Use digits, {separator} before the decimals, and no more decimals than the currency has.",
  "fees.rules.refused":
    "This rule was refused: an amount, the cap or the free days are outside what a rule may hold.",
  "fees.history.title": "Rule history",
  "fees.history.none": "No rule has been replaced or removed yet.",
  "fees.history.row": "{key}: {terms}. In force from {from} to {to}.",
  "fees.history.goneCategory": "A category no longer listed",
  "fees.history.goneCollection": "A collection no longer listed",

  "holds.queue.title": "Waiting for this title",
  "holds.queue.couldNotLoad": "Could not load the queue.",
  "holds.queue.couldNotCancel": "Could not cancel the hold.",
  "holds.queue.entry": "{position}. {name}, {card}",
  "holds.queue.placed": "since {date}",
  "holds.queue.cancel": "Cancel hold",
  "holds.queue.confirmCancel": "Cancel this hold for good",
  "holds.place.title": "Place a hold",
  "holds.place.search": "Find a title to hold",
  "holds.place.searchPlaceholder": "Title, author, ISBN or contents note",
  "holds.place.couldNotFind": "Could not search the catalogue.",
  "holds.place.noMatch": "No copy matches.",
  "holds.place.place": "Place hold",
  "holds.place.anyway": "Place anyway",
  "holds.place.couldNotPlace": "Could not place the hold.",
  "holds.place.queued":
    "In the queue for this title: number {position} in line.",
  "holds.place.queuedNoPlace": "In the queue for this title.",
  "holds.place.putAside":
    "A copy was in, so it is put aside for collection instead.",
  "holds.place.putAsideReadingRoom":
    "A copy was in, so it is put aside for collection instead, to read in the reading room.",
  "holds.refused.notHoldable":
    "No copy of this title can be lent, so it cannot be held.",
  "holds.refused.alreadyHasIt":
    "This patron has a copy of this title out or put aside already.",
  "holds.refused.alreadyWaiting":
    "This patron is already in this title's queue.",
  "holds.refused.patronBlocked":
    "This patron is blocked from borrowing. See their record.",
  "holds.refused.requestLimit":
    "This patron has as many requests open as the loan rule allows.",
  "holds.refused.lostRace":
    "Another request changed this title meanwhile. Try again.",
  "holds.refused.notWaiting":
    "This hold no longer waits: it was filled, cancelled or ran out.",
  "settings.mail.title": "Messages",
  "settings.mail.summary":
    "The words of every mail and page the server sends, in the library's own wording.",
  "mailTexts.intro":
    "Each message the server sends is built from sentences. Any of them can be put in the library's own words; the shipped text goes out wherever none is saved.",
  "mailTexts.inForce": "{language}, in use",
  "mailTexts.group.patrons": "Patrons",
  "mailTexts.group.security": "Accounts and security",
  "mailTexts.group.staff": "Staff",
  "mailTexts.group.shared": "Shared words",
  "mailTexts.badge.shipped": "Shipped text",
  "mailTexts.badge.library": "The library's wording",
  "mailTexts.badge.changed": "Shipped text changed",
  "mailTexts.badge.notInUse": "Not in use",
  "mailTexts.channel.mail": "Mail",
  "mailTexts.channel.telegram": "Telegram",
  "mailTexts.channel.webhook": "Webhook",
  "mailTexts.webhookDigest":
    "The webhook digest carries data and no sentences, so nothing in it is edited here.",
  "mailTexts.sharedSummary":
    "Greetings, dates and other words several messages read",
  "mailTexts.edit": "Edit",
  "mailTexts.editFor": "Edit {message}",
  "mailTexts.backToList": "Back to every message",
  "mailTexts.readsShared":
    "This message also reads the shared words, such as the greeting and the date.",
  "mailTexts.openShared": "Edit the shared words",
  "mailTexts.sharedHint":
    "These words go into every message that reads them. Each message's own preview shows them in place.",
  "mailTexts.save": "Save",
  "mailTexts.resetMessage": "Use the shipped text for the whole message",
  "mailTexts.resetConfirm":
    "Use the shipped text for every sentence of {message}? The library's wording for it in this language is deleted.",
  "mailTexts.resetKeyConfirm":
    "Use the shipped text for {field} in {message}? The library's wording for it is deleted.",
  "mailTexts.resetKey": "Use the shipped text",
  "mailTexts.writtenBy": "Written by {name}",
  "mailTexts.notInUseNotice":
    "Not in use: a release changed what this sentence must name, so the shipped text goes out until this one is fixed.",
  "mailTexts.changedNotice":
    "The shipped text changed since the library wrote its own. The library's wording still goes out.",
  "mailTexts.shippedThen": "Shipped when the library wrote its own",
  "mailTexts.shippedNow": "Shipped now",
  "mailTexts.keepMine": "Keep mine",
  "mailTexts.useNew": "Use the new text",
  "mailTexts.preview": "Preview",
  "mailTexts.previewRefused":
    "The preview waits until every sentence above can be sent.",
  "mailTexts.previewFailed": "Could not write the preview.",
  "mailTexts.insert": "Insert {name}",
  "mailTexts.required": "Every one is required: it keeps the mail usable.",
  "mailTexts.shipped": "Shipped:",
  "mailTexts.shippedBlank": "nothing",
  "mailTexts.form.one": "{label}, for one",
  "mailTexts.form.other": "{label}, for several",
  "mailTexts.role.subject": "Subject",
  "mailTexts.role.greeting": "Greeting",
  "mailTexts.role.greetingUnnamed": "Greeting without a name",
  "mailTexts.role.intro": "Introduction",
  "mailTexts.role.entry": "Line per book",
  "mailTexts.role.entryReadingRoom": "Line per book lent in the reading room",
  "mailTexts.role.ask": "Closing ask",
  "mailTexts.role.fee": "Fee",
  "mailTexts.role.closing": "Closing paragraph",
  "mailTexts.role.body": "Body",
  "mailTexts.role.bodyNamed": "Body naming the payer",
  "mailTexts.role.record": "Where it is recorded",
  "mailTexts.role.text": "Text",
  "mailTexts.role.whereLink": "Where, with a link",
  "mailTexts.role.whereNoLink": "Where, without a link",
  "mailTexts.role.ends": "When the link stops working",
  "mailTexts.role.endsInAnHour": "Code ends within the hour",
  "mailTexts.role.endsOn": "Code ends on a date",
  "mailTexts.role.more": "Books left out",
  "mailTexts.role.noName": "Borrower without a name",
  "mailTexts.role.untitled": "Book without a title",
  "mailTexts.role.days": "Days overdue",
  "mailTexts.role.inbox": "Desk counts",
  "mailTexts.role.long": "Date",
  "mailTexts.role.short": "Time",
  "mailTexts.role.month": "Month {number}",
  "mailTexts.message.patronOverdue": "Overdue books",
  "mailTexts.message.ready": "Ready to collect",
  "mailTexts.message.lapsing": "Collect soon",
  "mailTexts.message.dueSoon": "Due back soon",
  "mailTexts.message.autoRenewal": "Loans renewed by themselves",
  "mailTexts.message.expiry": "Registration ends soon",
  "mailTexts.message.fileLoan": "File loan link",
  "mailTexts.message.paidForYou": "Paid by another person",
  "mailTexts.message.verify": "Address check",
  "mailTexts.message.invite": "Account invitation",
  "mailTexts.message.reset": "Password reset",
  "mailTexts.message.passwordChanged": "Password changed",
  "mailTexts.message.overdueDigest": "Overdue digest",
  "mailTexts.message.deskCounts": "Desk counts",
  "mailTexts.message.patronSignIn": "Failed patron sign ins",
  "mailTexts.message.patronResets": "Password resets at their limit",
  "mailTexts.message.printOutage": "Print jobs with no printer online",
  "mailTexts.refusal.brace":
    "A brace is unmatched. Two braces in a row write one.",
  "mailTexts.refusal.unknownPlaceholder":
    "It names a placeholder this sentence does not take.",
  "mailTexts.refusal.missingPlaceholder":
    "It leaves out a placeholder this sentence needs.",
  "mailTexts.refusal.repeatedPlaceholder":
    "It names twice a placeholder the server fills with one of its own texts; name it once.",
  "mailTexts.refusal.fieldAccess":
    "A placeholder is written with a dot or a bracket, which a message cannot fill.",
  "mailTexts.refusal.formatSpec":
    "A placeholder carries a colon or an exclamation mark, which a message cannot fill.",
  "mailTexts.refusal.empty": "It is empty.",
  "mailTexts.refusal.control":
    "It holds a character a message cannot carry; a subject takes no line break.",
  "mailTexts.refusal.tooLong":
    "It is too long: 200 characters for a subject, 2,000 otherwise.",
  "mailTexts.refusal.other": "This sentence cannot be sent as written.",
  // A vendor record set's ebook (ticket 896): the book page's notice and the
  // public record's way in, in place of availability.
  "book.vendorRecord":
    "This record is the vendor's: it came with a record set, and the vendor's next load overwrites any edit made here. Readers reach the ebook through its links.",
  "public.online.badge": "Online",
  "public.online.read": "Read online",
  // The vendor record sets page (ticket 896), under the library settings.
  "recordSets.title": "Vendor record sets",
  "recordSets.linkHint":
    "Ebook packages a vendor supplies as MARC records, each loaded, published and withdrawn as one set.",
  "recordSets.libraryModeOnly":
    "Record sets are part of library mode. Turn library mode on to load a vendor's records.",
  "recordSets.couldNotLoad": "The record sets could not be loaded.",
  "recordSets.homeTitle": "Home",
  "recordSets.homeLabel": "List the sets' ebooks on Home",
  "recordSets.homeHint":
    "Off, Home's unfiltered list leaves them out. The Licensed ebook ownership filter always shows them.",
  "recordSets.empty": "No record sets yet.",
  "recordSets.createTitle": "New record set",
  "recordSets.name": "Name",
  "recordSets.vendor": "Vendor",
  "recordSets.create": "Make the set",
  "recordSets.counts": "On the shelf: {books}. Withdrawn: {withdrawn}.",
  "recordSets.showBooks": "Show the licensed ebooks",
  "recordSets.published": "In the public catalogue",
  "recordSets.publishedHint":
    "Readers find these ebooks in the published catalogue, with their links and the note below.",
  "recordSets.sru": "Over SRU",
  "recordSets.oai": "Over OAI",
  "recordSets.doorsHint":
    "SRU and OAI open only while the set is in the public catalogue.",
  "recordSets.note": "Public note",
  "recordSets.noteHint":
    "Shown on each record of the set, such as who may read the ebooks.",
  "recordSets.loadTitle": "Load records",
  "recordSets.kind": "What the file holds",
  "recordSets.kind.full":
    "The whole set: a record missing from the file is withdrawn",
  "recordSets.kind.delta":
    "Changes: new and changed records, and records marked deleted",
  "recordSets.kind.deletes": "Deletions: every record listed is withdrawn",
  "recordSets.pickFile": "Choose a MARC file",
  "recordSets.reading": "Reading the file...",
  "recordSets.folderFile": "Or a file in the record set folder",
  "recordSets.folderNone": "Choose a file",
  "recordSets.preview":
    "Records: {total}. To add: {add}. To update: {update}. To withdraw: {withdraw}. Refused: {refused}.",
  "recordSets.load": "Load",
  "recordSets.loading": "Loading...",
  "recordSets.progress": "Records applied: {done} of {total}.",
  "recordSets.progressUncounted": "Records applied: {done}.",
  "recordSets.unfinished":
    "The load of {file} stopped after record {position}.",
  "recordSets.resume": "Carry on loading",
  "recordSets.lastLoad":
    "Last load, {file}. Added: {added}. Updated: {updated}. Withdrawn: {withdrawn}. Refused: {refused}.",
  "recordSets.withdraw": "Withdraw every ebook",
  "recordSets.withdrawConfirm":
    "Every ebook of {name} goes to the trash and leaves the catalogue. Loading the same records again brings them back.",
  "recordSets.withdrawn": "Ebooks withdrawn: {count}.",
  "recordSets.purge": "Purge the withdrawn ebooks",
  "recordSets.purgeConfirm":
    "The withdrawn ebooks of {name} are deleted for good. This cannot be undone.",
  "recordSets.purged": "Ebooks purged: {count}.",
  "recordSets.delete": "Delete the set",
  "recordSets.deleteConfirm": "{name} and its load history are deleted.",
} as const;

/** Every message key. Adding one here requires a German translation. */
export type MessageKey = keyof typeof en;

/** The shape every locale must satisfy, exhaustively. */
export type Messages = Record<MessageKey, string>;
