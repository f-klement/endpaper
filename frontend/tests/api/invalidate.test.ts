/**
 * @vitest-environment node
 *
 * Tests for src/api/invalidate.ts: which cached queries a write drops.
 *
 * No DOM: every assertion is about a `QueryClient` and a set of keys, so this
 * file skips the 2s jsdom build the suite otherwise pays per file.
 */

import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it } from "vitest";

import * as auth from "../../src/api/generated/endpoints/auth/auth";
import * as backup from "../../src/api/generated/endpoints/backup/backup";
import * as books from "../../src/api/generated/endpoints/books/books";
import * as collections from "../../src/api/generated/endpoints/collections/collections";
import * as covers from "../../src/api/generated/endpoints/covers/covers";
import * as digitalCopies from "../../src/api/generated/endpoints/digital-copies/digital-copies";
import * as digitalLoans from "../../src/api/generated/endpoints/digital-loans/digital-loans";
import * as fees from "../../src/api/generated/endpoints/fees/fees";
import * as holds from "../../src/api/generated/endpoints/holds/holds";
import * as imports from "../../src/api/generated/endpoints/imports/imports";
import * as kosync from "../../src/api/generated/endpoints/kosync/kosync";
import * as labelsApi from "../../src/api/generated/endpoints/labels/labels";
import * as lcp from "../../src/api/generated/endpoints/lcp/lcp";
import * as library from "../../src/api/generated/endpoints/library/library";
import * as loans from "../../src/api/generated/endpoints/loans/loans";
import * as mailTexts from "../../src/api/generated/endpoints/mail-texts/mail-texts";
import * as news from "../../src/api/generated/endpoints/news/news";
import * as openAccess from "../../src/api/generated/endpoints/open-access/open-access";
import * as openathens from "../../src/api/generated/endpoints/openathens/openathens";
import * as opds from "../../src/api/generated/endpoints/opds/opds";
import * as patron from "../../src/api/generated/endpoints/patron/patron";
import * as patronValidation from "../../src/api/generated/endpoints/patron-validation/patron-validation";
import * as patrons from "../../src/api/generated/endpoints/patrons/patrons";
import * as pickups from "../../src/api/generated/endpoints/pickups/pickups";
import * as printing from "../../src/api/generated/endpoints/printing/printing";
import * as publicCatalogue from "../../src/api/generated/endpoints/public/public";
import * as purchaseSuggestions from "../../src/api/generated/endpoints/purchase-suggestions/purchase-suggestions";
import * as readwise from "../../src/api/generated/endpoints/readwise/readwise";
import * as recordReports from "../../src/api/generated/endpoints/record-reports/record-reports";
import * as recordSets from "../../src/api/generated/endpoints/record-sets/record-sets";
import * as settings from "../../src/api/generated/endpoints/settings/settings";
import * as stations from "../../src/api/generated/endpoints/stations/stations";
import * as statistics from "../../src/api/generated/endpoints/statistics/statistics";
import * as stocktakes from "../../src/api/generated/endpoints/stocktakes/stocktakes";
import * as stats from "../../src/api/generated/endpoints/stats/stats";
import * as system from "../../src/api/generated/endpoints/system/system";
import * as users from "../../src/api/generated/endpoints/users/users";
import * as visit from "../../src/api/generated/endpoints/visit/visit";
import * as welcome from "../../src/api/generated/endpoints/welcome/welcome";
import {
  HeadingUse,
  LabelKind,
  Locale,
  StatisticsPeriod,
  StatisticsTab,
} from "../../src/api/generated/model";
import { invalidateWith, isCatalogueQuery } from "../../src/api/invalidate";

/**
 * Every generated endpoint module, found rather than listed.
 *
 * A hand-written list of modules cannot see a new module, and new modules are
 * how endpoints have actually arrived here: five of the eleven modules
 * (`collections`, `system`, `backup`, `covers`, `imports`) were added after the
 * initial commit. A twelfth would have appeared in neither side of the
 * inventory assertion, so the equality would still have held and nobody would
 * have been made to place its keys. `catalogue()` is an allowlist, so they
 * would have defaulted to excluded: a new library-wide list going stale under
 * every write, silently.
 *
 * The named imports above stay, because building `KEYS` needs the getters
 * themselves and a glob gives back `unknown`.
 *
 * One directory level, not `**`: orval writes every tag module at
 * `endpoints/<tag>/<tag>.ts`, and since 8.31.0 also a barrel at
 * `endpoints/index.ts` that re-exports all of them. A recursive glob picked the
 * barrel up too and the inventory below counted every getter twice.
 */
const MODULES = import.meta.glob("../../src/api/generated/endpoints/*/*.ts", {
  eager: true,
}) as Record<string, Record<string, unknown>>;

/** A key for every query the app can hold, named by the getter that built it. */
const KEYS: Record<string, readonly unknown[]> = {
  listBooks: books.getListBooksQueryKey(),
  listBooksInfinite: books.getListBooksInfiniteQueryKey(),
  getBook: books.getGetBookQueryKey(7),
  getBookByAccession: books.getGetBookByAccessionQueryKey("200047116"),
  getScannedCopies: books.getGetScannedCopiesQueryKey({ code: "200047116" }),
  listCopies: books.getListCopiesQueryKey(7),
  getNotes: books.getGetNotesQueryKey(7),
  getCustomFields: books.getGetCustomFieldsQueryKey(7),
  listCustomFields: books.getListCustomFieldsQueryKey(),
  getQuotes: books.getGetQuotesQueryKey(7),
  listProgress: books.getListProgressQueryKey(7),
  enrichmentCandidates: books.getEnrichmentCandidatesQueryKey(7),
  // A book's references to the files it was catalogued from. A child of
  // `/api/books/{id}` and classified with notes, quotes and progress rather
  // than with copies: it changes when it is written through its own routes and
  // not when the catalogue moves. Nothing in the app writes one yet, and that
  // is the reason to place it now rather than later: the hook that eventually
  // does will find the classification already made rather than making it in a
  // hurry.
  listDigitalReferences: books.getListDigitalReferencesQueryKey(7),
  // Every flagged reference across the shelf, rather than one book's. Placed
  // with its per book sibling above and for the same reason: it changes when a
  // reference is written through its own routes. **Its membership also depends
  // on the shelf**, since a trashed book's references leave the list, and that
  // is the half nothing invalidates today. Nothing reads this key yet, so the
  // screen that first does has to decide whether trashing a book drops it here
  // as well; this line is where that decision belongs when it is taken.
  listMissingDigitalReferences: books.getListMissingDigitalReferencesQueryKey(),
  // The references under one root, read only by a folder sweep, which calls
  // the fetcher directly and caches nothing. Placed with its siblings: it
  // changes when a reference is written through its own routes.
  listDigitalReferencesUnderRoot:
    books.getListDigitalReferencesUnderRootQueryKey({
      root_label: "Books",
    }),
  // The requests for access to one digital copy that the viewer holds or made.
  // A child of `/api/books/{id}` classified with notes and quotes: it changes
  // only when a request is made or answered, through `useBookAccess`, which
  // invalidates this key itself. No catalogue write moves it. A merge does,
  // by moving requests onto the survivor, and merging duplicates calls
  // `everything()`, which covers it.
  listAccessRequests: books.getListAccessRequestsQueryKey(7),
  // A book's highlights, a child of `/api/books/{id}` classified with notes
  // and quotes: an import, a sharing change or a delete writes them through
  // `useBookHighlights` and the import hook, which invalidate this key. A merge
  // moves them onto the survivor, and merging calls `everything()`.
  getHighlights: books.getGetHighlightsQueryKey(7),
  // A book's images beside its shelf cover, a child of `/api/books/{id}`
  // classified with notes and quotes: `useBookCoverImages` writes them and
  // invalidates this key itself. Shelving one rewrites the book's cover, and
  // that hook drops the book too. A merge calls `everything()`.
  listCoverImages: books.getListCoverImagesQueryKey(7),
  // The headings a harvest suggested for a book, a child of `/api/books/{id}`
  // classified with notes and quotes: `useBookPendingHeadings` settles them
  // and invalidates this key, and a harvest drops every book's from its own
  // hook. A merge calls `everything()`.
  listPendingHeadings: books.getListPendingHeadingsQueryKey(7),
  // The heading field's vocabularies and suggestions, children of
  // `/api/books/{id}` that read the local vocabulary copy and the setting,
  // never the books table, so no book write moves them.
  listSuggestingVocabularies: books.getListSuggestingVocabulariesQueryKey(7),
  suggestHeadings: books.getSuggestHeadingsQueryKey(7, {
    scheme: "gnd",
    q: "Info",
    use: HeadingUse.subject,
  }),
  listAuthors: books.getListAuthorsQueryKey(),
  listAuthorSuggestions: books.getListAuthorSuggestionsQueryKey(),
  listSeries: books.getListSeriesQueryKey(),
  listLocations: books.getListLocationsQueryKey(),
  listDuplicates: books.getListDuplicatesQueryKey(),
  listTags: books.getListTagsQueryKey(),
  listClassifications: books.getListClassificationsQueryKey(),
  listTrash: books.getListTrashQueryKey(),
  listQuotes: books.getListQuotesQueryKey(),
  alreadyHeld: books.getAlreadyHeldQueryKey({ title: "Dune" }),
  exportBooks: books.getExportBooksQueryKey(),
  lookupIsbn: books.getLookupIsbnQueryKey({ isbn: "9780441013593" }),
  searchBooks: books.getSearchBooksQueryKey({ q: "dune" }),
  offerOpenAccess: books.getOfferOpenAccessQueryKey(7),
  // A book's OpenURL to the library's resolver, built from its title, ISBN
  // and DOI, so the book group drops it.
  readLibraryLink: books.getReadLibraryLinkQueryKey(7),
  // An admin's open access run, held in the server's memory and polled
  // while it goes. Outside `/api/books`, so no book write drops it.
  readOpenAccessRun: openAccess.getReadOpenAccessRunQueryKey(),
  // The catalogues a cataloguer may narrow one lookup to. Read off the
  // settings, so no book write moves it and no catalogue group holds it.
  listNarrowableCatalogues: books.getListNarrowableCataloguesQueryKey(),
  authorAuthority: books.getAuthorAuthorityQueryKey({
    author: "Ursula K. Le Guin",
  }),
  authorWikipedia: books.getAuthorWikipediaQueryKey({ lang: Locale.en }),
  listCollections: collections.getListCollectionsQueryKey(),
  // The published catalogue, and the **first seven keys in this file with no
  // session behind them**. They are deliberately not part of any write: see
  // "leaves the published catalogue to its own staleness rule" below.
  listPublicBooks: publicCatalogue.getListPublicBooksQueryKey(),
  listPublicBooksInfinite: publicCatalogue.getListPublicBooksInfiniteQueryKey(),
  getPublicBook: publicCatalogue.getGetPublicBookQueryKey(7),
  getPublicAvailability: publicCatalogue.getGetPublicAvailabilityQueryKey(7),
  listPublicNumberYears: publicCatalogue.getListPublicNumberYearsQueryKey(),
  getPublicNumbers: publicCatalogue.getGetPublicNumbersQueryKey(2025),
  listPublicNewArrivals: publicCatalogue.getListPublicNewArrivalsQueryKey(),
  listVisitBooks: visit.getListVisitBooksQueryKey(),
  listVisitBooksInfinite: visit.getListVisitBooksInfiniteQueryKey(),
  getVisitBook: visit.getGetVisitBookQueryKey(7),
  // A Lectern's name and when its pass ends. Not under `/api/books`, so a
  // catalogue write leaves it; nothing a member writes moves a pass.
  getVisitPass: visit.getGetVisitPassQueryKey(),
  listLoanRequests: loans.getListLoanRequestsQueryKey(),
  listLoans: loans.getListLoansQueryKey(),
  listOverdue: loans.getListOverdueQueryKey(),
  myOverdue: loans.getMyOverdueQueryKey(),
  // What declaring a loan lost would charge (ticket 844). A declare closes the
  // loan and a book found reopens what it charged, so `loans()` and `book()`
  // both drop it.
  lostCharge: loans.getLostChargeQueryKey(3),
  // The days a desk return may be dated (ticket 852), read when book drop
  // mode is turned on.
  deskBookDrop: loans.getDeskBookDropQueryKey(),
  getCirculation: loans.getGetCirculationQueryKey(),
  getCirculationStatistics: loans.getGetCirculationStatisticsQueryKey(),
  getStats: stats.getGetStatsQueryKey(),
  getSettings: settings.getGetSettingsQueryKey(),
  getFeatureFlags: settings.getGetFeatureFlagsQueryKey(),
  getLoginImage: settings.getGetLoginImageQueryKey(),
  getSenderHealth: settings.getGetSenderHealthQueryKey(),
  getCredentialKey: settings.getGetCredentialKeyQueryKey(),
  // The library's own wording of its mail (ticket 920), admin only.
  listMailTexts: mailTexts.getListMailTextsQueryKey(),
  // The patron validation door's switch and its callers, admin only.
  // Configuration under `/api/patron-validation`, so a catalogue write leaves
  // it. Its own writes move it, and so does a proxy's check, which stamps the
  // caller's last ask; no screen in this app makes either.
  getPatronValidation: patronValidation.getGetPatronValidationQueryKey(),
  // The classification schemes a heading may quote. Under `/api/settings`, so
  // a catalogue write leaves it; only the settings section writes a scheme,
  // and it refreshes this key itself.
  listClassificationSchemes: settings.getListClassificationSchemesQueryKey(),
  // Each subject vocabulary's local copy, admin only. Configuration like the
  // schemes above; only its own section starts a download, and it refreshes
  // this key itself.
  listVocabularies: settings.getListVocabulariesQueryKey(),
  // The curated catalogue registry, admin only. Configuration under
  // `/api/settings`, so a catalogue write leaves it; a pick or a drop answers
  // with the whole registry, which its hook writes into this key itself.
  getCatalogueRegistry: settings.getGetCatalogueRegistryQueryKey(),
  // Who changed the catalogue configuration, admin only and library mode
  // only. Under `/api/settings`, so a catalogue write leaves it; every write
  // that records a row drops this key in its own hook.
  getCatalogueHistory: settings.getGetCatalogueHistoryQueryKey(),
  // The catalogues an admin typed in by address, admin only. Configuration
  // under `/api/settings`, so a catalogue write leaves it; its own hooks edit
  // this key in place after each add, switch and removal.
  listAddedCatalogues: settings.getListAddedCataloguesQueryKey(),
  // The admin's patron register. Under `/api/patrons`, so a catalogue write
  // leaves it; only its own routes write a patron.
  searchPatrons: patrons.getSearchPatronsQueryKey({ q: "pat" }),
  // Who did what to a patron, a loan or a setting, admin only. Under
  // `/api/patrons`, so a catalogue write leaves it.
  staffActions: patrons.getStaffActionsQueryKey(),
  // A signed in patron's own first name and password date. Under
  // `/api/patron`, so a catalogue write leaves it. Read by `usePatron`, which
  // removes it whenever the patron's token goes, by any path.
  patronMe: patron.getPatronMeQueryKey(),
  // The desk's patron search (name, card or its last four), a POST like the
  // register search above but under `/api/patron-search`, so a catalogue write
  // leaves it; a patron write drops it through `EVERY_PATRON_SEARCH`.
  findPatrons: patrons.getFindPatronsQueryKey({ q: "pat" }),
  // The fields an admin defines for every patron, admin only. Under
  // `/api/patrons`, so a catalogue write leaves it; only its own routes write
  // one (`usePatronFieldDefinitions`).
  listPatronFields: patrons.getListPatronFieldsQueryKey(),
  // The signed in patron's own loans. Under `/api/patron`, so a catalogue write
  // leaves it. `usePatronCard` asks it again after a renewal and replaces it
  // with the answer to the forgetting switch; `usePatron` removes it with
  // `patronMe` when the token goes.
  patronLoans: patron.getPatronLoansQueryKey(),
  // The titles the signed in patron waits for. Under `/api/patron`, so a
  // catalogue write leaves it. `usePatronWaiting` asks it again after leaving a
  // queue, `useAskForIt` after an ask or a withdrawal, and `usePatron` removes
  // it with `patronMe` when the token goes.
  patronHolds: patron.getPatronHoldsQueryKey(),
  // The titles on the signed in patron's own private list. Under
  // `/api/patron`, so a catalogue write leaves it. `usePatronOwnList` asks it
  // again after a removal and `useKeepOnList` after keeping or removing a
  // title; `usePatron` removes it with `patronMe` when the token goes.
  patronList: patron.getPatronListQueryKey(),
  // The signed in patron's own purchase suggestions. Under `/api/patron`,
  // so a catalogue write leaves it. `usePatronOwnSuggestions` asks it again
  // after a suggestion is taken, and signing out drops it with the rest of
  // `/api/patron`.
  patronSuggestions: patron.getPatronSuggestionsQueryKey(),
  // The signed in patron's own fees and receipts. Under `/api/patron`, so a
  // catalogue write leaves it. `usePatronCard` asks it again after the
  // patron's own renewal, which can freeze a late fee into it, and `usePatron`
  // removes it with `patronMe` when the token goes. A payment, a waiver, a hand
  // charge or a void is made at the desk, in another browser whose writes
  // reach no patron's cache, so `usePatronOwnFees` reads it afresh on every
  // mount rather than wait on any of them.
  patronFees: patron.getPatronFeesQueryKey(),
  // Those the signed in patron answers for, with their loans and fees, at
  // home only. Under `/api/patron`, so a catalogue write leaves it; nothing
  // writes it, and `usePatronOwnGuaranteed` reads it afresh on every mount,
  // since a payment at the desk reaches no patron's cache.
  patronGuaranteed: patron.getPatronGuaranteedQueryKey(),
  // The signed in patron's own contact details, at home only. Under
  // `/api/patron`, so a catalogue write leaves it. `usePatronMyContact` writes
  // the answer of an edit or a confirmed code into it and asks it again after
  // an email ask; `usePatron` removes it with `patronMe` when the token goes.
  patronContact: patron.getPatronContactQueryKey(),
  // The signed in patron's whole card number and its bars, at home only.
  // Under `/api/patron`, so a catalogue write leaves it; nothing writes it, and
  // `usePatron` removes it with `patronMe` when the token goes.
  patronLibraryCard: patron.getPatronLibraryCardQueryKey(),
  // Whether the signed in patron has a due dates feed, at home only. Under
  // `/api/patron`, so a catalogue write leaves it. `usePatronOwnDueFeed`
  // writes its opens and stops into it, never the address; `usePatron` removes
  // it with `patronMe` when the token goes.
  patronDueFeed: patron.getPatronDueFeedQueryKey(),
  // A due dates feed itself, fetched by a calendar app and never by the page,
  // which builds no query on it. Under `/api/patron`, so a catalogue write
  // leaves it.
  dueDatesFeed: patron.getDueDatesFeedQueryKey("s3cret"),
  // The label sheets and the printer profiles. No write to the library can
  // make either stale; the admin's two saves write their answers into these
  // keys themselves (`useLabelSetup`).
  listLabelStocks: labelsApi.getListLabelStocksQueryKey(),
  listPrinterProfiles: labelsApi.getListPrinterProfilesQueryKey(),
  // The library's name and opening hours: the admin's copy, and the one
  // anybody reads in library mode. Under `/api/library`, so a catalogue write
  // leaves both; the admin's save writes its answer into the first key and
  // drops the second (`useLibraryProfile`).
  getLibraryProfile: library.getGetLibraryProfileQueryKey(),
  getPublicLibraryProfile: library.getGetPublicLibraryProfileQueryKey(),
  // The library's legal pages and address: the admin's copy, and the one
  // anybody reads in library mode. Under `/api/library`, so a catalogue write
  // leaves both; the admin's save writes its answer into the first key and
  // drops the second (`useLegalPages`).
  getLegalPages: library.getGetLegalPagesQueryKey(),
  getPublicLegalPages: library.getGetPublicLegalPagesQueryKey(),
  // The welcome screen: the admin's copy and the one a Lectern reads in
  // library mode. Under `/api/welcome`, so a catalogue write leaves both.
  getWelcomeSettings: welcome.getGetWelcomeSettingsQueryKey(),
  getWelcomeScreen: welcome.getGetWelcomeScreenQueryKey(),
  // Library news (ticket 884): the admin's list, and the copies the public
  // catalogue and a Lectern read. Under `/api/news`, `/api/public/news` and
  // `/api/visit/news`, so a catalogue write leaves all three; the editor's own
  // writes drop the admin's list (`useNews`).
  listNews: news.getListNewsQueryKey(),
  listPublicNews: publicCatalogue.getListPublicNewsQueryKey(),
  listVisitNews: visit.getListVisitNewsQueryKey(),
  // The overdue fee settings, the patron categories and the overdue rules,
  // admin only and library mode only. Under `/api/fees`, so a catalogue write
  // leaves all three; only the fees editor's own routes write them.
  getFeeSettings: fees.getGetFeeSettingsQueryKey(),
  listCategories: fees.getListCategoriesQueryKey(),
  listRules: fees.getListRulesQueryKey(),
  listCardRules: fees.getListCardRulesQueryKey(),
  // One patron category's loan terms, admin only. Under `/api/loans/circulation`
  // but not a book table derivative, so a catalogue write leaves it; only its
  // own save and reset routes write it, and a save of the default rule, which
  // a category without its own answers with. `useLoanTerms` stores the save's
  // answer and drops the key after a reset; `useCirculation` drops every
  // category's after a default rule save.
  getCategoryTerms: loans.getGetCategoryTermsQueryKey(3),
  // A collection's loan terms and a cell's, one category's on one collection,
  // admin only. Under `/api/loans/circulation` like a category's, and not a
  // book table derivative, so a catalogue write leaves them. Only the terms
  // routes write them, and a write to a key either falls back to moves what an
  // unset one reads (`circulation.terms_for`), so the screen reading them drops
  // them by path after any terms write.
  getCollectionTerms: loans.getGetCollectionTermsQueryKey(5),
  getCellTerms: loans.getGetCellTermsQueryKey(3, 5),
  // The loans of a lendable file, library mode only. Under
  // `/api/digital-loans`, so a catalogue write leaves them all. **Whether a
  // trashed book invalidates them is undecided**: trashing a book ends its
  // loans and the Shelf drops their rows here, and nothing invalidates them.
  // No screen reads these keys yet; the one that first does decides whether a
  // book write drops them, on this line.
  listDigitalLoans: digitalLoans.getListDigitalLoansQueryKey(),
  listMyDigitalLoans: digitalLoans.getListMyDigitalLoansQueryKey(),
  getDigitalLoanRule: digitalLoans.getGetDigitalLoanRuleQueryKey(),
  // The category the signed in member borrows under, library mode. Under
  // `/api/loans/circulation` but not a book table derivative, so a catalogue
  // write leaves it; only its own save writes it, whose answer `useLoanTerms`
  // stores.
  getMemberCategory: loans.getGetMemberCategoryQueryKey(),
  // A loan's marked file. **No write may invalidate it**: every fetch of this
  // key counts one of the borrower's three downloads, so a refetch a borrow or
  // a return set off would spend one unasked.
  downloadDigitalLoan: digitalLoans.getDownloadDigitalLoanQueryKey("1.sig"),
  // One patron's bill, one receipt and the fee log, admin only and library
  // mode only. Under `/api/patrons`, `/api/receipts` and `/api/fees`, so a
  // catalogue write leaves all three. A payment, a waiver and a hand charge
  // move the bill and the log, and a void its receipt as well.
  getPatronFees: fees.getGetPatronFeesQueryKey(7),
  getReceipt: fees.getGetReceiptQueryKey(7),
  feeLog: fees.getFeeLogQueryKey({ page: 1 }),
  payForAnotherView: fees.getPayForAnotherViewQueryKey(7),
  // A label plan, sent as a POST like the patron search above and placed
  // with the catalogue: an accession number assigned moves it.
  planLabels: labelsApi.getPlanLabelsQueryKey({
    book_ids: [7],
    kind: LabelKind.item,
    stock: "Avery L7651",
    scheme: "ddc",
  }),
  getPatron: patrons.getGetPatronQueryKey(7),
  // One patron's staff record, and the right of access export of it. Under
  // `/api/patron-records`, so a catalogue write leaves both. The record is
  // where the staff notes are read, so the three note writes drop it; a
  // return, a payment or a patron edit moves it without touching the key,
  // which is why `usePatronRecord` reads it with `staleTime: 0`. The export is
  // fetched as a download and never cached, so no write has a key to drop.
  getPatronRecord: patrons.getGetPatronRecordQueryKey(7),
  exportPatron: patrons.getExportPatronQueryKey(7),
  // A card plan, a POST query like the label plan. Under `/api/patrons`, so a
  // catalogue write leaves it: a card names a patron, never a book.
  planCards: patrons.getPlanCardsQueryKey({
    patron_ids: [7],
    stock: "ID-1, A4",
  }),
  listUsers: users.getListUsersQueryKey(),
  getMyAppearance: users.getGetMyAppearanceQueryKey(),
  getMyEmail: users.getGetMyEmailQueryKey(),
  getMyReports: users.getGetMyReportsQueryKey(),
  listEmails: users.getListEmailsQueryKey(),
  listTestAccounts: users.getListTestAccountsQueryKey(),
  getMySecurity: users.getGetMySecurityQueryKey(),
  listPasswordResets: users.getListPasswordResetsQueryKey(),
  listVerification: users.getListVerificationQueryKey(),
  authConfig: auth.getAuthConfigQueryKey(),
  me: auth.getMeQueryKey(),
  downloadBackup: backup.getDownloadBackupQueryKey(),
  // The newest archive the server took of itself, admin only. A catalogue
  // write takes no archive, so it leaves it.
  readScheduledBackup: backup.getReadScheduledBackupQueryKey(),
  getCover: covers.getGetCoverQueryKey(7, "jpg"),
  // One of those images as a file, read by URL in an `<img>` as the shelf
  // cover is and never through react-query.
  getCoverImage: covers.getGetCoverImageQueryKey(7, 3, "jpg"),
  getLoginBackground: covers.getGetLoginBackgroundQueryKey("jpg"),
  getWelcomeImage: covers.getGetWelcomeImageQueryKey("0123456789abcdef"),
  healthz: system.getHealthzQueryKey(),
  // The household's own OPDS servers. **Deliberately not catalogue queries**:
  // `isCatalogueQuery` is an allowlist over `/api/books`, and these are
  // configuration rather than anybody's shelf, so a write to a book must not
  // drop them. What a sync changes is the books it wrote, and those keys are
  // already here.
  listServers: opds.getListServersQueryKey(),
  listSyncableServers: opds.getListSyncableServersQueryKey(),
  // KOReader sync. The account is the member's own configuration; the inbox and
  // a book's linked documents move when a device pushes, which no write in this
  // app causes, or through the link and unlink hooks, which invalidate their
  // own keys. None is under `/api/books`, so a catalogue write leaves them.
  getKosyncAccount: kosync.getGetKosyncAccountQueryKey(),
  listKosyncInbox: kosync.getListKosyncInboxQueryKey(),
  listKosyncDocuments: kosync.getListKosyncDocumentsQueryKey(7),
  // The member's Readwise token state and the books waiting for a Book. Not
  // under `/api/books`, so a catalogue write leaves it; the save, remove and
  // pull hooks refresh it themselves. A book gaining a match shows here only
  // after the next pull, which is when the server learns of it too.
  getReadwiseAccount: readwise.getGetReadwiseAccountQueryKey(),
  // The truncated harvest run the card offers to carry on from. Not under
  // `/api/books`, so a catalogue write leaves it: only a harvest moves it, and
  // `useHarvestImport` asks it again after every apply and every refused read.
  resumableHarvest: imports.getResumableHarvestQueryKey(),
  importBatches: imports.getImportBatchesQueryKey(),
  // The admin's list of scanning stations. Not under `/api/books`, so a
  // catalogue write leaves it; showing a code and revoking one refresh it
  // themselves, and a device joining is noticed by the list's own polling.
  listStations: stations.getListStationsQueryKey(),
  // A stocktake walk: the caller's open ones, and one with its report. Not
  // under `/api/books`, so a catalogue write leaves them. A walk in progress
  // re-reads its own report after each push of scans, and a closed one is
  // frozen, so no write elsewhere makes either stale.
  listOpenStocktakes: stocktakes.getListOpenStocktakesQueryKey(),
  getStocktake: stocktakes.getGetStocktakeQueryKey(3),
  // A walker's search of the walk's owned copies. Not under `/api/books`, so a
  // catalogue write leaves it: a search is asked when the walker types, and a
  // tick, which may number the copy it names, asks it again itself.
  searchStocktakeCopies: stocktakes.getSearchStocktakeCopiesQueryKey(3, {
    q: "Nachsommer",
  }),
  // A book's lendable file, the list of them and the store they come from.
  // Under `/api/digital-copies`, not `/api/books`, so a catalogue write leaves
  // them. Only a write to a digital copy moves them, and no hook writes one yet.
  listDigitalCopies: digitalCopies.getListDigitalCopiesQueryKey(),
  getLendingStore: digitalCopies.getGetLendingStoreQueryKey(),
  getDigitalCopy: digitalCopies.getGetDigitalCopyQueryKey(7),
  // The library's LCP servers, admin only. Its one write answers the settings
  // as stored and `useLcpSettings` puts that answer in the cache; the test
  // writes nothing, so no write elsewhere makes it stale.
  getLcpSettings: lcp.getGetLcpSettingsQueryKey(),
  // The library's OpenAthens connector, admin only, for the LCP reason: its
  // one write answers the settings as stored, which `useOpenAthensSettings`
  // puts in the cache.
  getOpenathensSettings: openathens.getGetOpenathensSettingsQueryKey(),
  // Whether the signed in member has an LCP passphrase, and its hint. Under
  // `/api/lcp`, so a catalogue write leaves it. Only the passphrase PUT moves
  // it, and that PUT answers the hint as stored: the hook that first writes it
  // puts that answer in the cache or invalidates this key. No screen reads it
  // yet.
  getLcpPassphrase: lcp.getGetLcpPassphraseQueryKey(),
  // A loan's LCP licence. **No write may invalidate it**: the first fetch has
  // the License Server issue the licence, and every later one answers the
  // stored one, so a refetch changes nothing. A renew is the one write that
  // moves its end, and that refresh belongs to the server, not to this cache.
  getLcpLicence: lcp.getGetLcpLicenceQueryKey(7),
  // One title's holds queue, the desk's. Under `/api/holds`, so a catalogue
  // write leaves it; a loan write drops it, since a return fills a hold.
  listQueue: holds.getListQueueQueryKey({ book_id: 7 }),
  // The To fill list, the desk's: titles with a copy in and a patron waiting.
  // Under `/api/holds/fillable`; a loan write drops it, as it drops the queue.
  listFillable: holds.getListFillableQueryKey(),
  // The library statistics overview over one period. Not under `/api/books`,
  // so a catalogue write leaves it: an aggregate a book write barely moves,
  // asked again on mount once the shared half minute of staleness has passed.
  readOverview: statistics.getReadOverviewQueryKey({
    period: StatisticsPeriod.month,
  }),
  // The month end snapshot ledger and the ticker's beats, admin only. Its one
  // write, `POST /api/statistics/snapshots`, answers the ledger itself, so a
  // hook calling it puts that answer in the cache; no hook calls either yet,
  // and a catalogue write leaves it.
  readSnapshots: statistics.getReadSnapshotsQueryKey(),
  // The system tab's facts, admin only: the schema head and the last backup
  // and restore. Read only while that tab is open, and never stale
  // (`useSystemFacts`), so opening the tab asks again and a catalogue write
  // leaves it.
  readSystem: statistics.getReadSystemQueryKey(),
  // One tab of the library statistics, and the stocktake tab's table and
  // list: the overview's neighbours under `/api/statistics`, left alone by
  // every write for the same reason.
  readTab: statistics.getReadTabQueryKey(StatisticsTab.catalogue, {
    period: StatisticsPeriod.month,
  }),
  readStocktakes: statistics.getReadStocktakesQueryKey({
    period: StatisticsPeriod.month,
  }),
  // The collection and circulation tabs' tables and the weeding list, under
  // `/api/statistics` beside them and left alone for the same reason.
  readMostLent: statistics.getReadMostLentQueryKey({
    period: StatisticsPeriod.month,
  }),
  readCollections: statistics.getReadCollectionsQueryKey({
    period: StatisticsPeriod.month,
  }),
  readWeeding: statistics.getReadWeedingQueryKey({ months: 24 }),
  // The requests tab's queue table, titles waited for now. Under
  // `/api/statistics` beside the tab it sits on, left alone for its reason.
  readQueues: statistics.getReadQueuesQueryKey(),
  // The digital tab's table of files with every place taken, under
  // `/api/statistics` beside the tab, left alone for the same reason.
  readFileSaturation: statistics.getReadFileSaturationQueryKey({
    period: StatisticsPeriod.month,
  }),
  // The devices tab's uptime strip, admin only, under `/api/statistics`: the
  // stations' time online, which no write here moves, so every write leaves it.
  readDeviceUptime: statistics.getReadDeviceUptimeQueryKey({
    period: StatisticsPeriod.month,
  }),
  // The cash up over one period, admin only, under `/api/statistics`. A
  // payment, a waiver or a void changes it, so the fee hooks drop it beside
  // the bill; a catalogue write leaves it.
  readCashUp: statistics.getReadCashUpQueryKey(),
  // The hours tab's busy times, under `/api/statistics`: the desk's past work by
  // weekday and hour, which no write here moves, so every write leaves it,
  // as it leaves the other tabs.
  readBusyTimes: statistics.getReadBusyTimesQueryKey({
    period: StatisticsPeriod.month,
  }),
  // One year's visits counted at the door, admin only. Each visit write in
  // `useVisits` answers its year and puts it under this key, and an import
  // drops the year shown; a catalogue write leaves it.
  readVisits: statistics.getReadVisitsQueryKey({ year: 2026 }),
  // Whether a door counter's token is issued, and its dates, never the token.
  // Issuing and revoking each put their answer here (`useDoorCounter`);
  // nothing else moves it.
  readCounter: statistics.getReadCounterQueryKey(),
  // One year's return, admin only: the December snapshot, the month tallies
  // and the values typed in, never the live books table, so a catalogue
  // write leaves it. A typed value or its removal answers the return and puts
  // it here; a mapping write drops every year's (`useReturnMappings`).
  readReturn: statistics.getReadReturnQueryKey(2025),
  // The return's mappings: the collections, the closed stacks and the copies
  // standing at each location. Its two writes answer it and put the answer
  // here; read on mount, so a catalogue write leaves it to its staleness.
  readReturnMappings: statistics.getReadReturnMappingsQueryKey(),
  // The fetch inbox: one list and its counts. Under `/api/pickups`, so a
  // catalogue write leaves them; the inbox's own verbs and `loans()` drop
  // both, and the counts poll.
  listPickups: pickups.getListPickupsQueryKey(),
  countPickups: pickups.getCountPickupsQueryKey(),
  // The print queue: the jobs the member's session may print. Under
  // `/api/print/jobs`, so a catalogue write leaves it; marking a job printed
  // drops it (`usePrintQueue`), and the inbox poll asks again for slips queued
  // elsewhere.
  listPrintJobs: printing.getListPrintJobsQueryKey(),
  // The admin's print roles with their holders and queue counts. Under
  // `/api/print/roles`, so a catalogue write leaves it; every layout, hold,
  // let go and timing drops it (`usePrintRoles`), as does removing a printer
  // or revoking its device (`refreshDevices`), and the page polls it while open.
  listPrintRoles: printing.getListPrintRolesQueryKey(),
  // What patrons reported about records, under the scan field. Under
  // `/api/record-reports`, so a catalogue write leaves it; Done drops it
  // (`useRecordReports`), and the page asks again on mount.
  listRecordReports: recordReports.getListRecordReportsQueryKey(),
  // What patrons suggest the library buy, under the reports. Under
  // `/api/purchase-suggestions`, so a catalogue write leaves it; a decision
  // drops it (`usePurchaseSuggestions`), and the page asks again on mount.
  listPurchaseSuggestions:
    purchaseSuggestions.getListPurchaseSuggestionsQueryKey(),
  // A library's vendor record sets, one set's loads, and the files in the
  // record set folder, admin only. The set list is catalogue, since each row
  // counts Books; the loads and the folder are under `/api/record-sets` and a
  // book write leaves them, as the record sets page drops its own loads.
  listRecordSets: recordSets.getListRecordSetsQueryKey(),
  listRecordSetLoads: recordSets.getListRecordSetLoadsQueryKey(1),
  recordSetFolder: recordSets.getRecordSetFolderQueryKey(),
};

/**
 * A client holding one entry per key above.
 *
 * `setQueryData` rather than a fetch: what is under test is which entries a
 * filter selects, and an entry with data in it is selected the same way a
 * fetched one is.
 */
function populated(): QueryClient {
  const client = new QueryClient();
  for (const key of Object.values(KEYS)) client.setQueryData(key, {});
  return client;
}

let client: QueryClient;
beforeEach(() => {
  client = new QueryClient();
});

/** Wrap one key as the `Query` object the predicate is handed. */
function query(key: readonly unknown[]) {
  client.setQueryData(key, {});
  return client.getQueryCache().find({ queryKey: key, exact: true })!;
}

/** Which of the named keys a filter selected, as names rather than keys. */
function invalidatedBy(action: (client: QueryClient) => void): string[] {
  const client = populated();
  action(client);
  const stale = new Set(
    client
      .getQueryCache()
      .getAll()
      .filter((query) => query.state.isInvalidated)
      .map((query) => JSON.stringify(query.queryKey)),
  );
  return Object.entries(KEYS)
    .filter(([, key]) => stale.has(JSON.stringify(key)))
    .map(([name]) => name)
    .sort();
}

describe("the inventory is complete", () => {
  it("names every query key the generated client can build", () => {
    // A new endpoint arriving unclassified is the failure this exists for.
    // `catalogue()` is written as "everything under /api/books except two
    // outward lookups", so a third outward lookup would silently join every
    // write in the app and start re-spending somebody's quota. The only way
    // that is caught is by someone being made to place it.
    const generated = Object.values(MODULES).flatMap((module) =>
      Object.keys(module).filter(
        (name) => name.startsWith("get") && name.endsWith("QueryKey"),
      ),
    );

    const named = Object.keys(KEYS).map(
      (name) => `get${name[0]!.toUpperCase()}${name.slice(1)}QueryKey`,
    );

    expect(generated.sort()).toEqual(named.sort());
  });

  it("is reading the generated tree at all", () => {
    // A glob that matched nothing would make the assertion above pass for
    // ever, by comparing an empty list against an empty list.
    expect(Object.keys(MODULES).length).toBeGreaterThan(5);
  });
});

describe("the catalogue is everything derived from the books table", () => {
  it("holds the library-wide lists and every book's own record", () => {
    expect(
      invalidatedBy((client) => invalidateWith(client).catalogue()),
    ).toEqual([
      // Whether the scanned record is already held: a book write moves it, and
      // a stale "not held" hides the warning from the next copy scanned.
      "alreadyHeld",
      "getBook",
      // The same record found by its label's accession number, so a bulk
      // assign moves it as it moves the record.
      "getBookByAccession",
      // The copies a maintenance scan names: a label assigned or a copy
      // trashed moves the answer.
      "getScannedCopies",
      "getStats",
      // The imports an admin may undo: each row counts what of its import is
      // still on the shelf, so a trash or a restore moves it.
      "importBatches",
      "listAuthorSuggestions",
      "listAuthors",
      "listBooks",
      "listBooksInfinite",
      // Every facet carries a book_count, and enrichment can add a heading the
      // library has never held, so a write moves this list the way it moves the
      // tag list beside it.
      "listClassifications",
      "listCollections",
      "listCopies",
      // The custom field definitions, and the one entry here that is not about
      // a count: `CustomFieldOut` carries none. A definition is listed only
      // when a book the viewer can see, or one in their trash, holds a value
      // in it, or when no book does, so a book write moves which rows come
      // back rather than what they say.
      "listCustomFields",
      "listDuplicates",
      "listLoans",
      "listLocations",
      // The overdue page's list (#102), beside the count it is the detail of.
      "listOverdue",
      "listQuotes",
      // Each set counts its Books and its withdrawn ones.
      "listRecordSets",
      "listSeries",
      "listTags",
      "listTrash",
      // The in app overdue banner. A count over loans and books, so trashing a
      // book or returning a loan moves it, and it is drawn above the grid: the
      // one entry here whose staleness a reader meets before any list.
      "myOverdue",
      // A label plan: an accession number assigned or a copy trashed moves
      // which labels it places and which it refuses.
      "planLabels",
      // The weeding list: acted on row by row, so a copy just withdrawn or
      // trashed must leave it.
      "readWeeding",
    ]);
  });

  it("leaves the outward lookups alone", () => {
    // The point of the whole module. `searchBooks` is a billed Google Books
    // call carrying `staleTime: 5 * 60_000` precisely so that going back to
    // edit a draft does not re-spend the quota, and an invalidate ignores
    // staleTime. Adding a book used to refetch it.
    //
    // `authorAuthority` is the third, and it arrived the way the docstring on
    // `isCatalogueQuery` said one would: the inventory assertion above failed
    // on it rather than letting it default into every write. It asks lobid and
    // Wikidata, so it is not derived from the books table and no write to the
    // library can make it stale. It is also rate limited at 10 a minute
    // against lobid's published 30, which an invalidate would spend.
    //
    // `authorWikipedia` is the fourth, and it arrived the same way. It asks
    // Wikidata for which language editions hold an article about an author, so
    // no write to the library can make it stale either, and it shares
    // `authorAuthority`'s counter: an invalidate would spend a confirmation's
    // budget on a page render. It is the one of the four whose cost is paid on
    // navigation rather than on a deliberate act, which is why joining every
    // write would be the most expensive of the four mistakes.
    //
    // `offerOpenAccess` is the fifth, and arrived the same way. A refetch asks
    // Crossref, and Unpaywall, again on the member's lookup budget, which its
    // hook promises happens only on a press.
    expect(isCatalogueQuery(query(KEYS.offerOpenAccess!))).toBe(false);
    expect(isCatalogueQuery(query(KEYS.lookupIsbn!))).toBe(false);
    expect(isCatalogueQuery(query(KEYS.searchBooks!))).toBe(false);
    expect(isCatalogueQuery(query(KEYS.authorAuthority!))).toBe(false);
    expect(isCatalogueQuery(query(KEYS.authorWikipedia!))).toBe(false);
  });

  it("leaves the published catalogue to its own staleness rule", () => {
    // **Excluded by decision, and the decision is not the one the four outward
    // lookups get.** Those four are excluded because no write can make them
    // stale. These seven can, a loan included: editing a book does change what a visitor sees,
    // and a typed figure changes a year of the library in numbers.
    //
    // What decides it is who pays. The public queries are the only ones in
    // this file with no session behind them, and they are answered under a
    // rate limit keyed on the **source address**, which behind a reverse proxy
    // is close to a global cap shared with every real visitor. Joining the
    // catalogue group would make a signed-in member's writes spend that budget:
    // a bulk import would fire a public request per write and could 429 the
    // catalogue for the people it was published for. That is the same shape as
    // `searchBooks` spending a billed quota, arrived at from the other side.
    //
    // What is given up is small and bounded. A signed-out reader never calls
    // any of this, because a session with no writes never invalidates
    // anything; the only client holding both is an admin previewing through
    // "See what a visitor sees", and every public hook carries
    // `staleTime: 60_000`, so that preview is at most a minute behind.
    //
    // Measured rather than read off the regex: `/api/public/books` is not in
    // `LIBRARY_WIDE`, and `BOOK_RECORD` is anchored at `^/api/books/`, so
    // `/api/public/books/7` misses it. The infinite spelling resolves to the
    // same path, because `pathOf` steps over orval's marker.
    for (const name of [
      "listPublicBooks",
      "listPublicBooksInfinite",
      "getPublicBook",
      "getPublicAvailability",
      "listPublicNumberYears",
      "getPublicNumbers",
      "listPublicNewArrivals",
    ]) {
      expect(isCatalogueQuery(query(KEYS[name]!)), name).toBe(false);
    }
  });

  it("leaves the catalogue in the building to refetch when its mode opens", () => {
    // A station's desk writes can make these stale, a loan changing a title's
    // copies in. They carry no `staleTime`, so opening the Catalogue mode asks
    // again, and a member's bulk write never refetches a list nobody on that
    // client is looking at.
    for (const name of [
      "listVisitBooks",
      "listVisitBooksInfinite",
      "getVisitBook",
    ]) {
      expect(isCatalogueQuery(query(KEYS[name]!)), name).toBe(false);
    }
  });

  it("leaves a book's children to the hooks that write them", () => {
    // Notes, quotes, progress, enrichment candidates, the custom field values
    // and access requests change only through their own mutations, each of
    // which invalidates its own key.
    for (const name of [
      "getNotes",
      "getQuotes",
      "listProgress",
      "enrichmentCandidates",
      "getCustomFields",
      "listAccessRequests",
      "getHighlights",
      "listCoverImages",
      "listPendingHeadings",
      "listKosyncDocuments",
    ]) {
      expect(isCatalogueQuery(query(KEYS[name]!)), name).toBe(false);
    }
  });

  it("leaves the heading field's reads of the vocabulary copy alone", () => {
    for (const name of ["listSuggestingVocabularies", "suggestHeadings"]) {
      expect(isCatalogueQuery(query(KEYS[name]!)), name).toBe(false);
    }
  });

  it("counts the custom field definitions as part of the catalogue", () => {
    // **This asserted the opposite until the definitions were scoped**, on the
    // ground that adding or deleting a book changes nothing about which fields
    // the household has defined. The definitions are unchanged; which of them
    // the caller is told about is not. A field is listed only when a book the
    // viewer can see, or one in their trash, holds a value in it, or when no
    // book does, so trashing, restoring, purging or making a book private
    // moves the list. It is the one entry here with no `book_count`, which is
    // why the old comment read as settled.
    expect(isCatalogueQuery(query(KEYS["listCustomFields"]!))).toBe(true);
  });

  it("leaves the accounts and the settings alone", () => {
    for (const name of [
      "getSettings",
      // A measurement of the reminder channels rather than anything derived
      // from the books table, and admin only: no write to the library can make
      // it stale, and a member's copy of it does not exist.
      "getSenderHealth",
      // The library's own wording of its mail: configuration, admin only,
      // and nothing about the books table.
      "listMailTexts",
      // Which proxies may ask whether a patron is valid: configuration, admin
      // only, and nothing about the books table.
      "getPatronValidation",
      // The desk's loan rule and retention, admin only. The returned loans it
      // counts came back before the cutoff, so a return today moves nothing it says.
      "getCirculation",
      // What deleted loans left, admin only. A prune, a purge or a merge
      // writes it and a privacy change renames an item; the prune invalidates
      // it itself, and the settings screen it is read on refetches on mount
      // after any of the others, which happen on other screens.
      "getCirculationStatistics",
      // The days a desk return may be dated: the calendar and the clock set
      // them, and no write to the books table moves either.
      "deskBookDrop",
      "getFeatureFlags",
      "listUsers",
      "getMyAppearance",
      // A member's own address and, for an admin, every member's. Per member
      // data on `/api/users`, so no write to the books table can make either
      // stale, and the only writes that can are their own two routes, which
      // invalidate their own keys. Named here rather than left to the count:
      // the grouping is decided by the query's **path**, so a key joins or
      // misses a group by its URL rather than by anything about its name.
      "getMyEmail",
      // An admin's own report mail switches: per account data on
      // `/api/users`, written only by its own route, which sets its own key.
      "getMyReports",
      "listEmails",
      "listTestAccounts",
      "searchPatrons",
      "staffActions",
      "findPatrons",
      "getPatron",
      "getPatronRecord",
      "exportPatron",
      "planCards",
      "patronMe",
      "patronLoans",
      "patronFees",
      "patronContact",
      "authConfig",
      "me",
      "healthz",
      "getKosyncAccount",
      "listKosyncInbox",
      "listLabelStocks",
      "listPrinterProfiles",
      "getLibraryProfile",
      "getPublicLibraryProfile",
      "getLegalPages",
      "getPublicLegalPages",
      "getWelcomeSettings",
      "getWelcomeScreen",
      "listNews",
      "listPublicNews",
      "listVisitNews",
      "listDigitalCopies",
      "getDigitalCopy",
      "getLendingStore",
      "listDigitalLoans",
      "listMyDigitalLoans",
      "getDigitalLoanRule",
      "downloadDigitalLoan",
      // A bill, a receipt and the fee log: money rather than the books table.
      "getPatronFees",
      "getReceipt",
      "feeLog",
      "payForAnotherView",
      "getLcpSettings",
      "getOpenathensSettings",
      "getLcpPassphrase",
      "getLcpLicence",
      // A title's holds queue: patrons waiting, not the books table.
      "listQueue",
      "listFillable",
      // The library statistics overview, under `/api/statistics`: counts over
      // the whole library rather than any list a catalogue write redraws.
      "readOverview",
      // The snapshot ledger: which month ends were taken, not the books table.
      "readSnapshots",
      "readSystem",
      "readTab",
      "readStocktakes",
      "readMostLent",
      "readCollections",
      "readQueues",
      "readFileSaturation",
      "readDeviceUptime",
      "readCashUp",
      // The hours tab and the visits typed in or imported: the door and the
      // desk, not the books table.
      "readBusyTimes",
      "readVisits",
      "readCounter",
      // The yearly return reads snapshots, tallies and typed values. Its
      // mappings read the books table, but are read on mount and left to their
      // staleness, as their key above says.
      "readReturn",
      "readReturnMappings",
    ]) {
      expect(isCatalogueQuery(query(KEYS[name]!)), name).toBe(false);
    }
  });
});

describe("listings covers both spellings of the library list", () => {
  it("matches the grid as well as the paginated list", () => {
    // The defect this module was built for. The grid is `useListBooksInfinite`,
    // whose key is `["infinite", "/api/books", params]`, and react-query
    // matches element by element, so the hand-written `["/api/books"]` at four
    // call sites compared "/api/books" against "infinite" and missed it.
    expect(
      invalidatedBy((client) => invalidateWith(client).listings()),
    ).toEqual(["listBooks", "listBooksInfinite", "planLabels"]);
  });

  it("is what a hand-written key would have missed", () => {
    // Stated as an assertion rather than as prose, so nobody re-introduces the
    // shorter spelling believing it equivalent.
    const missed = invalidatedBy((client) =>
      client.invalidateQueries({ queryKey: ["/api/books"] }),
    );
    expect(missed).toEqual(["listBooks"]);
  });
});

describe("loans covers the lending views and the list that draws one", () => {
  it("takes the loans list, the approval queue, the holds queue, the overdue list, the count, the fetch inbox and the listings", () => {
    // The reason it is a group at all: the loans page and the overdue page
    // perform the same write, and the loans page's hand-assembled version was
    // missing the overdue list.
    expect(invalidatedBy((client) => invalidateWith(client).loans())).toEqual([
      "countPickups",
      "listBooks",
      "listBooksInfinite",
      "listFillable",
      "listLoanRequests",
      "listLoans",
      "listOverdue",
      "listPickups",
      "listQueue",
      "lostCharge",
      "myOverdue",
    ]);
  });

  it("leaves a book's own record alone", () => {
    // Narrower than `book()` on purpose: returning a loan from a list has no
    // book id to hand, and dropping every cached record to avoid naming one
    // is what this module exists to stop.
    const client = populated();
    invalidateWith(client).loans();
    expect(client.getQueryState(KEYS.getBook!)?.isInvalidated).toBe(false);
    expect(client.getQueryState(KEYS.getStats!)?.isInvalidated).toBe(false);
  });
});

describe("book covers one book and the lists that show it", () => {
  it("takes the record, its copies, the listings, the loans, the approval queue, the holds queue and the stats", () => {
    expect(invalidatedBy((client) => invalidateWith(client).book(7))).toEqual([
      "getBook",
      "getStats",
      "listBooks",
      "listBooksInfinite",
      "listCopies",
      "listLoanRequests",
      "listLoans",
      "listOverdue",
      "listQueue",
      "lostCharge",
      "myOverdue",
      "planLabels",
      "readLibraryLink",
    ]);
  });

  it("leaves another book's record alone", () => {
    const client = populated();
    const other = books.getGetBookQueryKey(8);
    client.setQueryData(other, {});
    invalidateWith(client).book(7);
    expect(client.getQueryState(other)?.isInvalidated).toBe(false);
  });
});

describe("everything is the whole cache", () => {
  it("spares nothing, including the session", () => {
    expect(
      invalidatedBy((client) => invalidateWith(client).everything()),
    ).toEqual(Object.keys(KEYS).sort());
  });
});
