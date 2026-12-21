/**
 * What a write makes stale.
 *
 * Every mutation in the app has to say which cached queries its write
 * invalidated. Eleven of them said "all of them", by calling
 * `queryClient.invalidateQueries()` with no key, and that is not free: a
 * keyless invalidate refetches every **mounted** query on the page, whatever
 * it is about and whatever staleTime it was given.
 *
 * Measured on 2026-08-26, with the suite's own network stub counting requests:
 *
 * | Flow | Mounted queries | Refetched, keyless | Refetched, narrowed |
 * |---|---|---|---|
 * | BookDetail, delete a curated tag | 10 | 10 | 5 |
 * | BookDetail, undo a delete | 10 | 10 | 5 |
 * | ScanPage, confirm a book found by search | 4 | 4 | 2 |
 *
 * The scan row is the one that costs money rather than time. `useSearchBooks`
 * carries `staleTime: 5 * 60_000` and a comment saying that going back to edit
 * a draft must not re-spend the Google Books quota. An invalidate ignores
 * staleTime, so confirming a book found by search re-ran the search: one
 * billed call per book added that way, and the comment was describing
 * something that had stopped being true.
 *
 * So the vocabulary here is four groups, smallest first, and the call sites
 * pick one instead of assembling keys. What each one covers is a fact about
 * this API and is stated once, here.
 */

import { useMemo } from "react";

import {
  useQueryClient,
  type Query,
  type QueryClient,
} from "@tanstack/react-query";

import {
  getAlreadyHeldQueryKey,
  getListAuthorSuggestionsQueryKey,
  getListAuthorsQueryKey,
  getGetBookQueryKey,
  getGetScannedCopiesQueryKey,
  getListBooksInfiniteQueryKey,
  getListBooksQueryKey,
  getListCopiesQueryKey,
  getListCustomFieldsQueryKey,
  getListDuplicatesQueryKey,
  getListLocationsQueryKey,
  getListQuotesQueryKey,
  getListSeriesQueryKey,
  getListClassificationsQueryKey,
  getListTagsQueryKey,
  getListTrashQueryKey,
  getReadLibraryLinkQueryKey,
} from "./generated/endpoints/books/books";
import { getListCollectionsQueryKey } from "./generated/endpoints/collections/collections";
import { getImportBatchesQueryKey } from "./generated/endpoints/imports/imports";
import {
  getListLoanRequestsQueryKey,
  getListLoansQueryKey,
  getListOverdueQueryKey,
  getMyOverdueQueryKey,
} from "./generated/endpoints/loans/loans";
import {
  getListFillableQueryKey,
  getListQueueQueryKey,
} from "./generated/endpoints/holds/holds";
import { getPlanLabelsQueryKey } from "./generated/endpoints/labels/labels";
import {
  getCountPickupsQueryKey,
  getListPickupsQueryKey,
} from "./generated/endpoints/pickups/pickups";
import { getListRecordSetsQueryKey } from "./generated/endpoints/record-sets/record-sets";
import { getGetStatsQueryKey } from "./generated/endpoints/stats/stats";
import { getReadWeedingQueryKey } from "./generated/endpoints/statistics/statistics";

/**
 * The marker orval puts in front of an infinite query's path.
 *
 * Read off a generated key rather than written as `"infinite"`, because it is
 * the whole reason this module exists. The library grid is
 * `useListBooksInfinite`, whose key is `["infinite", "/api/books", params]`,
 * and react-query matches a filter key element by element: `["/api/books"]`
 * compares `"/api/books"` against `"infinite"` and does not match. Four call
 * sites invalidated `["/api/books"]` by hand, each with a comment about
 * dropping "the book caches", and all four missed the grid, which is the book
 * cache a reader actually looks at.
 */
const INFINITE = getListBooksInfiniteQueryKey()[0];

/**
 * The marker orval puts in front of the path of a query sent as a POST, such
 * as the label plan: `["POST", "/api/labels/plan", body]`. Stepped over for
 * the infinite marker's reason, read off a generated key for the same one.
 */
const POSTED = getPlanLabelsQueryKey()[0];
/** The label plan's own path, which the book writes drop (`book`, `listings`). */
const PLAN = getPlanLabelsQueryKey()[1];

/** The endpoint path a key is about, with either marker stepped over. */
function pathOf(query: Query): unknown {
  const [first, second] = query.queryKey;
  return first === INFINITE || first === POSTED ? second : first;
}

/** Both spellings of the library list: the paginated one and the grid. */
const BOOKS = getListBooksQueryKey()[0];

/**
 * The library-wide views derived from the books table.
 *
 * Every one of these is a list or a count over books, so adding, removing or
 * editing a book changes it. `TagOut`, `LocationOut` and `CollectionOut` all
 * carry a `book_count`, which is why the tag, shelf and collection lists are
 * here rather than treated as separate vocabularies. A count is the commonest
 * reason to be here and not the rule: the custom field definitions carry none
 * and are here because a book write changes which of them the caller is told
 * about at all.
 *
 * Paths only, so a key carrying paging or filter parameters matches the same
 * way a bare one does.
 */
const LIBRARY_WIDE: ReadonlySet<unknown> = new Set([
  BOOKS,
  getListAuthorsQueryKey()[0],
  getListAuthorSuggestionsQueryKey()[0],
  getListSeriesQueryKey()[0],
  getListLocationsQueryKey()[0],
  getListDuplicatesQueryKey()[0],
  getListTagsQueryKey()[0],
  // The classification facets, for the same reason the tag list is here: every
  // entry carries a `book_count`, so adding, trashing or enriching a book moves
  // it. Enrichment is the case that matters, because it is the one that creates
  // headings rather than counting them: applying a catalogue record can add a
  // Dewey number the library has never held, and without this the filter panel
  // would not offer it until the cache aged out.
  getListClassificationsQueryKey()[0],
  getListTrashQueryKey()[0],
  // The custom field definitions. **Here for a different reason from every
  // other entry, and it is the one entry that is not about a count.** The
  // others carry a `book_count`; `CustomFieldOut` deliberately carries none.
  // What makes this list derived from the books table is which rows it
  // returns: a definition is listed only when a book the viewer can see, or
  // one in their trash, holds a value in it, or when no book does. So
  // trashing, restoring, purging or making a book private moves it, and
  // clearing the last value a viewer can see on a field whose other carriers
  // are hidden takes the row away. `backend/fields.py` holds the three arms.
  getListCustomFieldsQueryKey()[0],
  getListQuotesQueryKey()[0],
  getListCollectionsQueryKey()[0],
  getGetStatsQueryKey()[0],
  getListLoansQueryKey()[0],
  // The in app overdue count, which the library page draws as a banner. It is
  // a count over loans and books, so it moves when a book is trashed or a loan
  // comes back, and it is the one entry here whose staleness a reader meets
  // before they meet any list: the banner is above the grid.
  getMyOverdueQueryKey()[0],
  // The overdue page's own list (#102). Same reasoning as the count above it,
  // one level of detail down: it is a list over loans and books, so a returned
  // loan or a trashed book changes it. Separate from `listLoans` because it is
  // a separate path, and react-query matches on the path.
  getListOverdueQueryKey()[0],
  // The scan card's "you already have this" answer. Derived from the books
  // table, so every book write moves it: without this a cached "not held"
  // outlives the save, and a second copy scanned within the staleTime shows
  // no warning.
  getAlreadyHeldQueryKey()[0],
  // The copies a maintenance scan names. A label just assigned, a copy
  // trashed or one made private moves the answer, and a cached one would
  // open a record the scan no longer names, or say a fresh label names
  // nothing.
  getGetScannedCopiesQueryKey()[0],
  // A label plan. A list of copies with their accession numbers and class
  // numbers, so assigning a number, trashing a copy or making one private
  // moves it; a cached plan would refuse a copy just numbered. Indexed past
  // the POST marker.
  getPlanLabelsQueryKey()[1],
  // The weeding list. A list a librarian acts on row by row rather than an
  // aggregate: a copy withdrawn or trashed and still listed is weeded twice,
  // and a CSV taken then carries it.
  getReadWeedingQueryKey()[0],
  // The imports an admin may undo. Each row counts what of its import is
  // still on the shelf, so trashing or restoring a book moves it, and an
  // import adds a row.
  getImportBatchesQueryKey()[0],
  // The vendor record sets. Each row counts its Books and its withdrawn ones,
  // so a load, a withdraw, a trash or a restore of a set Book moves it.
  getListRecordSetsQueryKey()[0],
]);

/**
 * One book's own record, for any book.
 *
 * A wide invalidate has no id to hand, so this is a pattern rather than a key.
 * `copies` is here and the other children of `/api/books/{id}` are not: a copy
 * list is a list of books and moves when the catalogue does, whereas notes,
 * quotes, progress and enrichment candidates change only when written through
 * their own hooks, which invalidate them there. `tests/api/invalidate.test.ts`
 * pins both halves of that.
 *
 * **One endpoint breaks that sentence, and it is why `everything()` exists.**
 * Merging duplicates writes all four without going through any of those hooks:
 * it moves a deleted book's notes, quotes, progress and reading statuses onto
 * the survivor. So `DuplicatesPage` does not call this group.
 *
 * **A copy found by its accession number is the same record under its label**,
 * so it is here too: a bulk assign or a merge moves which copy a code answers
 * with, and a cached 404 would hide a label just numbered.
 */
const BOOK_RECORD = /^\/api\/books\/(\d+(\/copies)?|accession\/[^/]+)$/;

/**
 * What declaring one loan lost would charge (ticket 844). Keyed by loan, so a
 * pattern: a declare closes the loan and a book found settles what it charged,
 * and a cached figure would offer a charge the loan no longer carries.
 */
const LOST_CHARGE = /^\/api\/loans\/\d+\/replacement$/;

function isLostCharge(query: Query): boolean {
  const path = pathOf(query);
  return typeof path === "string" && LOST_CHARGE.test(path);
}

/**
 * Whether a cached query is part of the catalogue.
 *
 * Exported for the inventory test, which walks every query key the generated
 * client can produce and asserts each one is classified deliberately. That
 * test is the guard on the five exclusions below, all of which are outward
 * calls this app does not own: `/api/books/lookup` (Open Library),
 * `/api/books/search` (Google Books, billed), `/api/books/authors/authority`
 * (lobid and Wikidata, rate limited at 10 a minute),
 * `/api/books/authors/wikipedia` (Wikidata, sharing that same counter) and
 * `/api/books/{id}/open-access` (Crossref and Unpaywall, on the member's
 * lookup budget, outside `BOOK_RECORD` by its path). None is derived from the
 * books table, so none belongs to any write, and a sixth one arriving unclassified fails
 * that test rather than quietly joining every invalidate.
 *
 * **The third and the fourth both arrived exactly that way.** `authorAuthority`
 * landed with the author identifier work and `authorWikipedia` with the author
 * card's outward link, and the inventory assertion failed on each in turn,
 * which is why this sentence can be written in the past tense twice.
 *
 * **The fourth is the one whose cost is paid on a page render** rather than on
 * a deliberate act, so an invalidate would spend a member's confirmation budget
 * by navigation. That is the sharpest version of what this list is for.
 *
 * **The published catalogue is outside all of this too, and for a different
 * reason, which is why it is a separate paragraph rather than a fifth item
 * above.** Those four cannot be made stale by a write. `/api/public/books`,
 * `/api/public/books/{id}` and its `/availability` can: editing or lending a
 * book does change what a visitor sees.
 * They are excluded because of who pays for the refresh. They are the only
 * queries here with no session behind them, answered under a rate limit keyed
 * on the **source address**, which behind a reverse proxy is close to a global
 * cap shared with every real visitor; joining the catalogue group would make a
 * signed-in member's writes spend that budget, and a bulk import could 429 the
 * catalogue for the people it was published for.
 *
 * What that gives up is bounded: a signed-out reader never invalidates anything,
 * so the only client holding both is an admin previewing, and every public hook
 * carries a sixty second `staleTime`. **It falls out of the path predicates today
 * rather than out of a rule**, since `BOOK_RECORD` is anchored at
 * `^/api/books/` and `/api/public/books` is not in `LIBRARY_WIDE`, so
 * `tests/api/invalidate.test.ts` pins it as a decision instead of leaving it an
 * accident of path shape.
 */
export function isCatalogueQuery(query: Query): boolean {
  const path = pathOf(query);
  if (LIBRARY_WIDE.has(path)) return true;
  return typeof path === "string" && BOOK_RECORD.test(path);
}

export interface Invalidate {
  /**
   * The library list, in both its spellings.
   *
   * For a write that changes what a book row says without changing which
   * books exist: a merged author, a returned loan, a renamed collection.
   */
  listings: () => void;

  /**
   * The lending views, and the library list that draws a loan.
   *
   * For a write that changes who has what: a loan recorded, a loan returned.
   * The loans list, the overdue list and the in app count, plus the library
   * listings, because a book row draws its own `active_loan`.
   *
   * **One group rather than the same four keys assembled at each call site.**
   * The loans page and the overdue page perform the identical write, and
   * spelling out what it makes stale twice is how the second one comes to be
   * missing a key: the loans page invalidated the count and the list and not
   * the overdue page's own list, which is a screen going stale behind a
   * reader's back button.
   */
  loans: () => void;

  /**
   * One book, and the lists that show it.
   *
   * The record and its copies, plus the listings, the loans, the statistics
   * and the in app overdue count: a status or ownership change is counted by
   * `/api/stats`, and that page is one tap away.
   */
  book: (bookId: number) => void;

  /**
   * Everything this API derives from the books table.
   *
   * For a write that changes which books exist or what several of them say:
   * adding, deleting, restoring, importing, a bulk action, a curated tag
   * removed from every book, or an edit to a field the indexes are built from
   * (author, series, shelf).
   */
  catalogue: () => void;

  /**
   * The whole cache, accounts and settings included.
   *
   * Two callers, and both earn it: restoring a backup replaces every row in
   * the database, and merging duplicates moves notes, loans and reading
   * statuses between books with no viewer-independent account of what moved.
   * Moving one copy between duplicate titles is the second's: a title it
   * empties is deleted and its holds and list entries move.
   */
  everything: () => void;
}

/** The vocabulary above, bound to this render's client. */
export function useInvalidate(): Invalidate {
  const queryClient = useQueryClient();
  return useMemo(() => invalidateWith(queryClient), [queryClient]);
}

/** The same vocabulary outside a component, for a caller holding a client. */
export function invalidateWith(queryClient: QueryClient): Invalidate {
  const drop = (predicate: (query: Query) => boolean) =>
    void queryClient.invalidateQueries({ predicate });

  return {
    listings: () =>
      drop((query) => {
        const path = pathOf(query);
        // The plan too: an author merge moves the author mark a label carries.
        return path === BOOKS || path === PLAN;
      }),

    loans: () => {
      const own = new Set<unknown>([
        BOOKS,
        getListLoansQueryKey()[0],
        getListOverdueQueryKey()[0],
        getMyOverdueQueryKey()[0],
        // The approval queue: a loan write, a desk checkout among them, is
        // what files, approves or closes a request.
        getListLoanRequestsQueryKey()[0],
        // A title's holds queue: a return fills the first waiting hold, so
        // without it the queue still lists a patron whose copy is waiting.
        getListQueueQueryKey()[0],
        // The fetch inbox and its Desk count: an approval puts a copy aside,
        // a desk return may capture one for a hold, a checkout collects one.
        getListPickupsQueryKey()[0],
        getCountPickupsQueryKey()[0],
        // The To fill list: a return, a place or a cancel moves who is first in line.
        getListFillableQueryKey()[0],
      ]);
      drop((query) => own.has(pathOf(query)) || isLostCharge(query));
    },

    book: (bookId) => {
      // Built from the generated key getters rather than by pasting the paths
      // together, so a regeneration that moves an endpoint moves this with it.
      const own = new Set<unknown>([
        getGetBookQueryKey(bookId)[0],
        // A label plan names this book's copy, its call number and whether it
        // is owned, and a book write changes all three. A dialog on the same
        // page would otherwise show a plan the PDF no longer matches.
        PLAN,
        getListCopiesQueryKey(bookId)[0],
        // The library link is built from the title, ISBN and DOI a book write
        // may change, and accepting an open access DOI is one.
        getReadLibraryLinkQueryKey(bookId)[0],
        BOOKS,
        getListLoansQueryKey()[0],
        getGetStatsQueryKey()[0],
        // Returning a loan from a book page is the commonest way the overdue
        // banner stops being true, and it is drawn on the page the reader goes
        // back to.
        getMyOverdueQueryKey()[0],
        // And the list that banner links to, for the same reason: a loan
        // returned from a book page is a row that has to leave that page.
        getListOverdueQueryKey()[0],
        // A lend from a book page of a copy on an approval shelf files a
        // request rather than a loan, and the page shows it waiting.
        getListLoanRequestsQueryKey()[0],
        // A return from a book page fills the first hold on its title.
        getListQueueQueryKey()[0],
      ]);
      drop((query) => own.has(pathOf(query)) || isLostCharge(query));
    },

    catalogue: () => drop(isCatalogueQuery),

    // The only keyless invalidate in the app. `houseRules.test.ts` holds that.
    everything: () => void queryClient.invalidateQueries(),
  };
}
