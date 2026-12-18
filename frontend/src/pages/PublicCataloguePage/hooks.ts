/**
 * The public catalogue's data, and the only file here that touches the client.
 *
 * Nothing outside a `hooks.ts` imports from `api/generated/endpoints`, and this
 * page is no exception to that rule despite being the one page a stranger can
 * open.
 *
 * **No token is attached and none is needed.** `customFetch` sends an
 * `Authorization` header only when one is stored, so these calls are identical
 * whether a member happens to be signed in or not. They are also the only calls
 * in the app that answer 404 rather than 401 when they are refused, because an
 * unpublished catalogue must not confirm that this deployment has one.
 */

import {
  keepPreviousData,
  useQueryClient,
  type InfiniteData,
} from "@tanstack/react-query";
import { useEffect, useState, useSyncExternalStore } from "react";

import {
  getGetPublicAvailabilityQueryKey,
  useGetPublicAvailability,
  useCountAVisit,
  useGetPublicBook,
  useGetPublicNumbers,
  useListPublicBooksInfinite,
  useListPublicNewArrivals,
  useListPublicNews,
  useListPublicNumberYears,
} from "../../api/generated/endpoints/public/public";
import {
  getPatronHoldsQueryKey,
  getPatronListQueryKey,
  usePatronListAdd,
  usePatronListRemove,
  usePatronReportAProblem,
  usePatronRequest,
  usePatronWithdrawRequest,
} from "../../api/generated/endpoints/patron/patron";
import type {
  PageLibraryBookOut,
  PatronRequestOut,
  PublicAvailability,
  PublicNewsItemOut,
  PublicNumbersOut,
  LibraryBookOut,
} from "../../api/generated/model";
import { ApiError, onPatronTokenChanged, patronToken } from "../../api/mutator";
import {
  catalogueParams,
  type CatalogueFilterValues,
} from "../components/CatalogueFilters";

/**
 * Whether this page load has counted its visit. Module state, so it lives as
 * long as the loaded page and no longer: **nothing is stored on the reader's
 * device**, no cookie and no storage, which is what lets the count go without
 * a consent banner (`routers/public.py`, `count_a_visit`).
 */
let visitCounted = false;

/**
 * Count one virtual visit (HRS7) the first time any public screen mounts in
 * this page load. A refused count (an unpublished catalogue, the rate limit)
 * says nothing to the reader: `mutate` swallows it, and the flag stays set so
 * a refusal is not retried on every screen.
 */
export function useCountTheVisit(): void {
  const { mutate } = useCountAVisit();
  useEffect(() => {
    if (visitCounted) return;
    visitCounted = true;
    mutate();
  }, [mutate]);
}

/** Forget this load's visit, so a test can mount a page as a fresh load. */
export function forgetTheVisit(): void {
  visitCounted = false;
}

/** How many records one page of the public catalogue holds. */
export const PUBLIC_PAGE_SIZE = 24;

export interface UsePublicCatalogueResult {
  /** Every page fetched so far, flattened, in order. */
  books: LibraryBookOut[];
  total: number;
  /** True while the first page is on its way, not while a later one is. */
  isLoading: boolean;
  error: unknown;
  /** True when the server said there is no published catalogue here. */
  isClosed: boolean;
  hasMore: boolean;
  isLoadingMore: boolean;
  loadMore: () => void;
}

/**
 * The published catalogue, page by page, accumulating.
 *
 * **An infinite query, and the first version was a plain one.** That version
 * returned a single page and nothing accumulated, so "Show more" replaced the
 * results instead of adding to them; worse, with no cached data for the new
 * page's key, `total` was 0 for the length of the request, which made
 * `hasMore` false, took the button out of the DOM under the reader who had
 * just pressed it and dropped focus to `body`. `Home/hooks.ts` had already met
 * that and its comment names it.
 *
 * `keepPreviousData` is what holds the list still while a new search runs. The
 * grid emptying and redrawing between debounce windows is a visual bug there
 * and a focus bug here.
 *
 * **More pages arrive behind a button, never by scrolling**, which is the
 * page's decision rather than this hook's; what this owes it is a `loadMore`
 * that can be called from one and a `hasMore` that does not flicker.
 *
 * `copyIn` is the available now filter, which the server answers only while
 * the library shows availability; the page offers it only then.
 */
export function usePublicCatalogue(
  query: string,
  filters: CatalogueFilterValues,
  copyIn = false,
): UsePublicCatalogueResult {
  const result = useListPublicBooksInfinite(
    {
      q: query || undefined,
      ...catalogueParams(filters),
      copy_in: copyIn || undefined,
      page_size: PUBLIC_PAGE_SIZE,
    },
    {
      query: {
        initialPageParam: 1,
        placeholderData: keepPreviousData,
        // `retry: false` so a closed catalogue answers immediately rather than
        // after three attempts at a 404 that is never going to change.
        retry: false,
        staleTime: 60_000,
        // The server counts a first page with a typed term as a search (DSC1),
        // so a refetch on returning to the tab would count the reader twice.
        refetchOnWindowFocus: false,
        getNextPageParam: nextPageParam,
      },
    },
  );

  return {
    ...catalogueOf(result.data),
    isLoading: result.isLoading,
    error: result.error,
    isClosed: isNotFound(result.error),
    // React Query's own answer, not arithmetic over a `total` that is 0 while a
    // request is in flight. That arithmetic is what unmounted the button.
    hasMore: result.hasNextPage,
    isLoadingMore: result.isFetchingNextPage,
    loadMore: () => void result.fetchNextPage(),
  };
}

/**
 * Stop asking once the pages so far account for every matching row.
 *
 * Returning undefined is what tells React Query there is no next page.
 */
function nextPageParam(
  lastPage: PageLibraryBookOut,
  allPages: PageLibraryBookOut[],
): number | undefined {
  const loaded = allPages.reduce((count, page) => count + page.items.length, 0);
  return loaded < lastPage.total ? allPages.length + 1 : undefined;
}

/**
 * The pages fetched so far as one list, and the match count the first one
 * reports; empty before any page has arrived.
 */
function catalogueOf(data: InfiniteData<PageLibraryBookOut> | undefined): {
  books: LibraryBookOut[];
  total: number;
} {
  if (data === undefined) return { books: [], total: 0 };
  return {
    books: data.pages.flatMap((page) => page.items),
    total: data.pages[0]?.total ?? 0,
  };
}

export interface UsePublicBookResult {
  book: LibraryBookOut | undefined;
  isLoading: boolean;
  error: unknown;
  /** A book that is not published, does not exist, or is in the trash. */
  isMissing: boolean;
}

/**
 * One published record.
 *
 * `isMissing` collapses three server answers into one, deliberately: the
 * backend answers 404 for a book that never existed, one somebody trashed and
 * one a member marked private, so that a stranger cannot count through ids to
 * learn how many private books a library holds. A client that told them apart
 * would give back exactly what the server withheld.
 */
export function usePublicBook(bookId: number): UsePublicBookResult {
  const result = useGetPublicBook(bookId, {
    query: { retry: false, staleTime: 60_000 },
  });

  return {
    book: result.data,
    isLoading: result.isLoading,
    error: result.error,
    isMissing: isNotFound(result.error),
  };
}

/**
 * Whether one published record is on the shelf or on loan, or `undefined`
 * while that is unknown or not shown.
 *
 * **A failure of any kind reads as "not shown"**, and the 404 is the usual
 * one: the server answers it while the library has not switched availability
 * on, which is the default. The record above it is unaffected, so there is
 * nothing for the reader to be told.
 */
export function usePublicAvailability(
  bookId: number,
): PublicAvailability | undefined {
  const result = useGetPublicAvailability(bookId, {
    query: { retry: false, staleTime: 60_000 },
  });
  return result.data?.status;
}

/**
 * The library news on the published catalogue (ticket 884), newest first.
 * Empty until answered, and on the 404 of a closed catalogue, which the
 * listing already draws.
 */
export function usePublicNews(): PublicNewsItemOut[] {
  return (
    useListPublicNews({ query: { retry: false, staleTime: 60_000 } }).data ?? []
  );
}

export interface UsePublicNumbersResult {
  /** The ended years published, newest first, once read. */
  years: number[] | undefined;
  /** The year asked, else the newest listed; undefined until listed or where none is. */
  year: number | undefined;
  /** The chosen year's totals, once read. */
  numbers: PublicNumbersOut | undefined;
  /** The routes answered 404: the switch is off, or the year is not served. */
  isMissing: boolean;
}

/**
 * "The library in numbers" (ticket 930): the years, and one year's totals,
 * the newest unless `year` names another. Asks nothing while `shown` is false,
 * which is the server's own `public_numbers_shown`.
 */
export function usePublicNumbers(
  shown: boolean,
  year: number | undefined,
): UsePublicNumbersResult {
  const years = useListPublicNumberYears({
    query: { enabled: shown, retry: false, staleTime: 60_000 },
  });
  const chosen = year ?? years.data?.years[0];
  const numbers = useGetPublicNumbers(chosen ?? 0, {
    query: { enabled: shown && chosen !== undefined, retry: false },
  });
  return {
    years: years.data?.years,
    year: chosen,
    numbers: numbers.data,
    isMissing: isNotFound(years.error) || isNotFound(numbers.error),
  };
}

export interface UsePublicNewArrivalsResult {
  /** The newest titles, newest first, once read. */
  books: LibraryBookOut[] | undefined;
  /** The route answered 404: the switch is off or nothing is published. */
  isMissing: boolean;
}

/**
 * "New on the shelf" (ticket 883): the latest titles the catalogue shows.
 * Asks nothing while `shown` is false, which is the server's own
 * `public_new_arrivals_shown`.
 */
export function usePublicNewArrivals(
  shown: boolean,
): UsePublicNewArrivalsResult {
  const result = useListPublicNewArrivals({
    query: { enabled: shown, retry: false, staleTime: 60_000 },
  });
  return { books: result.data, isMissing: isNotFound(result.error) };
}

/**
 * Whether a failure was the server saying "there is nothing here".
 *
 * Orval types the error as the endpoint's declared error body rather than as
 * what the mutator actually throws, so the status is only reachable through
 * this guard. Same shape as `useSettings().isForbidden`.
 */
function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/**
 * Why the desk refused a patron's request, by the server's `code`, or `other`
 * for any failure without one (ticket 825, phase 27).
 */
export type RequestRefusal =
  | "card_expired"
  | "patron_blocked"
  | "fee_blocked"
  | "request_limit"
  | "already_requested"
  | "already_has_it"
  | "not_holdable"
  | "no_copy_in"
  | "other";

const REFUSAL_CODES: ReadonlySet<string> = new Set([
  "card_expired",
  "patron_blocked",
  "fee_blocked",
  "request_limit",
  "already_requested",
  "already_has_it",
  "not_holdable",
  "no_copy_in",
]);

export function requestRefusalOf(error: unknown): RequestRefusal | null {
  if (error == null) return null;
  const code = error instanceof ApiError ? error.code : undefined;
  return code !== undefined && REFUSAL_CODES.has(code)
    ? (code as RequestRefusal)
    : "other";
}

export interface UseAskForItResult {
  /** Whether a patron is signed in on this tab; nobody else may ask. */
  signedIn: boolean;
  ask: () => void;
  isAsking: boolean;
  asked: boolean;
  /**
   * The copy put aside is on a reading room shelf: it is offered to read in
   * the room, lent for the day once collected (ticket 848). False before an
   * answer, and wherever a copy that may go home was in.
   */
  readInTheRoom: boolean;
  /**
   * The patron's own place in the title's queue where every copy was out
   * (ticket 843, phase 5), or `null` where a copy was put aside.
   */
  position: number | null;
  refusal: RequestRefusal | null;
  /** Give back the copy put aside; the page may then ask again. */
  withdraw: () => void;
  isWithdrawing: boolean;
  withdrawn: boolean;
  /**
   * What was withdrawn: a place in the queue, a copy put aside, or `null`
   * where this page's ask was refused (`already_requested` after a reload)
   * and so never learned which the patron held.
   */
  withdrew: Withdrew | null;
  withdrawFailed: boolean;
}

/**
 * A signed in patron asking for this record's title to be put aside at the
 * desk, or withdrawing that. The patron's token is the mutator's, attached to
 * `/api/patron/` alone, so a member signed in on this browser asks nothing.
 * Either answer rereads the title's availability, since a copy just put aside
 * or given back moves it, and the patron's Waiting list, since either may
 * join or leave a queue.
 */
export function useAskForIt(bookId: number): UseAskForItResult {
  const signedIn = useSyncExternalStore(
    onPatronTokenChanged,
    () => patronToken() !== null,
  );
  const queryClient = useQueryClient();
  const reread = () =>
    Promise.all([
      queryClient.invalidateQueries({
        queryKey: getGetPublicAvailabilityQueryKey(bookId),
      }),
      queryClient.invalidateQueries({ queryKey: getPatronHoldsQueryKey() }),
    ]);
  // Read before the withdrawal resets the ask, which is all that knew.
  const [held, setHeld] = useState<Withdrew | null>(null);
  const asking = usePatronRequest({ mutation: { onSuccess: reread } });
  const withdrawing = usePatronWithdrawRequest({
    mutation: {
      onSuccess: () => {
        asking.reset();
        return reread();
      },
    },
  });
  return {
    signedIn,
    ask: () => {
      withdrawing.reset();
      asking.mutate({ data: { book_id: bookId } });
    },
    isAsking: asking.isPending,
    asked: asking.isSuccess,
    readInTheRoom: asking.data?.in_building === true,
    position: queuedAt(asking.data),
    refusal: requestRefusalOf(asking.error),
    withdraw: () => {
      setHeld(heldBy(asking.data));
      withdrawing.mutate({ data: { book_id: bookId } });
    },
    isWithdrawing: withdrawing.isPending,
    withdrawn: withdrawing.isSuccess,
    withdrew: withdrawing.isSuccess ? held : null,
    withdrawFailed: withdrawing.isError,
  };
}

/** What a patron's withdraw gives up: a place in the queue or a copy put aside. */
export type Withdrew = "place" | "copy";

/** What the ask answered was filed, or `null` where it answered no filing. */
function heldBy(answer: PatronRequestOut | undefined): Withdrew | null {
  if (answer === undefined) return null;
  return answer.outcome === "hold" ? "place" : "copy";
}

/** The patron's place in line where the ask queued, else `null`. */
function queuedAt(answer: PatronRequestOut | undefined): number | null {
  return answer?.outcome === "hold" ? answer.position : null;
}

/** Why keeping a title on the patron's list failed, or `other` for any failure without a code. */
export type ListRefusal = "list_full" | "other";

export interface UseKeepOnListResult {
  /** Whether a patron is signed in on this tab; nobody else keeps a list. */
  signedIn: boolean;
  keep: () => void;
  isKeeping: boolean;
  /** Kept by this page, and not taken off since. */
  kept: boolean;
  /** Take the title kept by this page off the list again. */
  remove: () => void;
  isRemoving: boolean;
  removed: boolean;
  refusal: ListRefusal | null;
}

/**
 * A signed in patron keeping this record's title on their private list
 * (ticket 886), or taking it off again. The page does not ask whether the
 * title is on the list already: keeping is idempotent and answers the entry,
 * which is what a removal names. A removal answered 404 is an entry gone
 * meanwhile, so it reads as removed. Either answer rereads the patron's list.
 */
export function useKeepOnList(bookId: number): UseKeepOnListResult {
  const signedIn = useSyncExternalStore(
    onPatronTokenChanged,
    () => patronToken() !== null,
  );
  const queryClient = useQueryClient();
  const reread = () =>
    queryClient.invalidateQueries({ queryKey: getPatronListQueryKey() });
  const keeping = usePatronListAdd({ mutation: { onSettled: reread } });
  const removing = usePatronListRemove({
    mutation: {
      onSettled: (_data, error) => {
        if (error == null || isNotFound(error)) keeping.reset();
        return reread();
      },
    },
  });
  const removed =
    removing.isSuccess || (removing.isError && isNotFound(removing.error));
  return {
    signedIn,
    keep: () => {
      removing.reset();
      keeping.mutate({ data: { book_id: bookId } });
    },
    isKeeping: keeping.isPending,
    kept: keeping.isSuccess,
    remove: () => {
      if (keeping.data !== undefined)
        removing.mutate({ entryId: keeping.data.id });
    },
    isRemoving: removing.isPending,
    removed,
    refusal: listRefusalOf(removed ? null : (keeping.error ?? removing.error)),
  };
}

function listRefusalOf(error: unknown): ListRefusal | null {
  if (error == null) return null;
  return error instanceof ApiError && error.code === "list_full"
    ? "list_full"
    : "other";
}

export interface UseReportAProblemResult {
  /** Whether a patron is signed in on this tab; nobody else may report. */
  signedIn: boolean;
  report: (body: string) => void;
  isSending: boolean;
  sent: boolean;
  failed: boolean;
}

/**
 * A signed in patron telling the library that something on this record is
 * wrong (ticket 887). The answer is an empty 204 and the patron is told only
 * that the library has been told (Q359), so nothing is reread. The token is the
 * mutator's patron token, as `useAskForIt` says.
 */
export function useReportAProblem(bookId: number): UseReportAProblemResult {
  const signedIn = useSyncExternalStore(
    onPatronTokenChanged,
    () => patronToken() !== null,
  );
  const sending = usePatronReportAProblem();
  return {
    signedIn,
    report: (body) =>
      sending.mutate({ data: { book_id: bookId, body: body.trim() } }),
    isSending: sending.isPending,
    sent: sending.isSuccess,
    failed: sending.isError,
  };
}
