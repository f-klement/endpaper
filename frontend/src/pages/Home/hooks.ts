/**
 * Data for the library grid, and the choices this browser remembers about it.
 *
 * This is the whole of Home's contact with the API. The page and its
 * components receive plain values and callbacks, so regenerating the client
 * changes this file and nothing else on the page.
 *
 * **`useLibrary` returns the library and nothing a browser remembered.** Every
 * member of it is a request or something derived from one, and the remembered
 * choices are the three hooks below it, each of which is one cluster behind one
 * name. It had grown the other way: ten of its members were a view, a column
 * set and a list of saved searches, and the interface, the page and two panels
 * each paid a line per member. `tests/pages/Home/hooks.test.tsx` holds the rule
 * as a guard, because a preference read through this hook works, so no other
 * test would see it come back.
 *
 * **Where the counter went.** Two of those preferences were derived from the
 * mode on every render and a counter was bumped by every write so the next
 * render would re-read what had just been stored. `lib/preference.ts` notifies
 * its readers instead, so the counter, the wrapper that bumped it and the
 * comment explaining both are gone. What was load bearing in that comment did
 * not go with it: that the mode is fetched and so a state initialiser would
 * capture the household's answer, and that a fallback for reading is not one for
 * writing, are now `useCatalogueScope` in `app/hooks.ts`.
 */

import {
  keepPreviousData,
  useQueryClient,
  type InfiniteData,
} from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import {
  useCatalogueScope,
  useLibraryMode,
  usePreference,
  useScopedPreference,
  type RememberedPerScope,
} from "../../app/hooks";

import {
  useBulkAction,
  useListBooks,
  useListClassifications,
  useListLocations,
  useListBooksInfinite,
  useListTags,
  useSelectScanned,
} from "../../api/generated/endpoints/books/books";
import { useListCollections } from "../../api/generated/endpoints/collections/collections";
import { useMyOverdue as useMyOverdueQuery } from "../../api/generated/endpoints/loans/loans";
import {
  getGetSettingsQueryKey,
  useGetSenderHealth,
  useGetSettings,
  useListVocabularies,
  useUpdateSettings,
} from "../../api/generated/endpoints/settings/settings";
import {
  AVAILABLE_COLUMNS,
  DEFAULT_COLUMNS,
  isDefaultColumns,
  libraryColumnsPreference,
  toggledColumns,
  type ColumnKey,
} from "../../lib/libraryColumns";
import type { CatalogueMode } from "../../lib/catalogueMode";
import { libraryViewPreference, type LibraryView } from "../../lib/libraryView";
import {
  BulkAction,
  OwnershipStatus,
  type BookOut,
  type BulkResult,
  type ClassificationFacets,
  type CollectionOut,
  type LocationOut,
  type OverdueSender,
  type PageBookOut,
  type ScannedListOut,
  type SenderHealth,
  type SettingsOut,
  type TagOut,
  type VocabularyOut,
} from "../../api/generated/model";
import { useInvalidate } from "../../api/invalidate";
import { readFilters, toParams } from "../../lib/bookFilters";
import {
  savedSearchesPreference,
  withSearchDeleted,
  withSearchSaved,
  type SavedSearch,
} from "../../lib/savedSearches";
import { useToast } from "../../app/toast";
import { useSortedByName, useTranslation } from "../../i18n";
import type { BookFilters } from "./types";

/** Rows per request. Enough to fill a wide grid without over-fetching. */
export const PAGE_SIZE = 24;

export interface UseLibraryResult {
  filters: BookFilters;
  /**
   * Change one filter or several, leaving the rest alone.
   *
   * One door rather than a setter per field. Eleven of them cost the type, the
   * hook and every caller a line each to add a filter, and gave a caller
   * nothing it could not have written itself.
   *
   * Applying a saved search goes through the same door: a saved search holds a
   * complete `BookFilters`, so a patch naming every key is a replacement. That
   * is why there is no separate whole-set setter.
   *
   * **A search stored before a field existed is now a replacement too, where it
   * used to be a merge, and the reason the merge was safer has gone.** The
   * stored entry was parsed and cast, so a field a later version added was
   * simply absent from the patch and the spread left whatever the reader
   * currently had. That was chosen because the alternative was `undefined`
   * reaching `toParams`. Entries are rebuilt from `DEFAULT_FILTERS` outwards
   * now, so every field is present with a real value and `undefined` cannot
   * arise; what the old behaviour actually delivered was a blend of the saved
   * view and the reader's current one, which is not the view they named.
   * Applying a saved search gives that search.
   *
   * A control that picks one value out of a list filter comes through here too,
   * with the patch `lib/bookFilters.ts` builds for it.
   */
  update: (patch: Partial<BookFilters>) => void;
  /**
   * Whether the origin filter is offered: library mode, where harvests exist.
   * The harvest run filter follows it, though only a link draws its chip.
   */
  offersOrigin: boolean;

  locations: LocationOut[];
  /** The collections the caller may be told about, for the filter. */
  collections: CollectionOut[];
  classifications: ClassificationFacets | undefined;

  books: BookOut[];
  total: number;
  tags: TagOut[];

  isLoading: boolean;
  /** Results are on screen but a newer query is still running. */
  isStale: boolean;
  error: unknown;
  refetch: () => void;

  hasMore: boolean;
  isLoadingMore: boolean;
  loadMore: () => void;
}

export function useLibrary(): UseLibraryResult {
  // Read once as the initial value rather than kept in sync, so clicking a
  // filter afterwards is not fought by the URL. What the parameters mean is
  // `lib/bookFilters.ts`.
  const [searchParams] = useSearchParams();
  const [filters, setFilters] = useState<BookFilters>(() =>
    readFilters(searchParams),
  );

  const update = useCallback(
    (patch: Partial<BookFilters>) =>
      setFilters((current) => ({ ...current, ...patch })),
    [],
  );

  // **Held at null outside library mode rather than cleared**, because the API
  // refuses `origin` and `harvest` there with a 403: a link or a saved search
  // carrying either would otherwise turn a household's whole grid into an
  // error. Masked on the way out rather than written back, so a deep link
  // opened before the flags arrive keeps its filter once they say library mode.
  //
  // **Only a listing carrying either waits for the flags**, so a household's
  // first paint, which carries neither, waits for nothing. Without the wait a
  // deep link painted the whole unfiltered shelf first and then replaced it.
  const offersOrigin = useLibraryMode();
  const flagsSettled = useCatalogueScope() !== undefined;
  const byOrigin = filters.origin !== null || filters.harvest !== null;
  const shown = useMemo(
    () =>
      offersOrigin || !byOrigin
        ? filters
        : { ...filters, origin: null, harvest: null },
    [filters, offersOrigin, byOrigin],
  );

  const pages = useBookPages(shown, flagsSettled || !byOrigin);
  const lists = useFilterPanelLists();
  return { filters: shown, update, offersOrigin, ...lists, ...pages };
}

/**
 * The lists the filter panel and the selection bar offer.
 *
 * Tags and locations drive the filter panel only. A failure there costs the
 * panel, not the grid, so their errors are deliberately not surfaced.
 */
function useFilterPanelLists(): Pick<
  UseLibraryResult,
  "locations" | "collections" | "classifications" | "tags"
> {
  const tags = useListTags();
  const locations = useListLocations({ query: { staleTime: 5 * 60_000 } });
  // Cached like the locations, and for the same reason: how a library has
  // divided its shelf changes far less often than what is on it.
  const collections = useListCollections({ query: { staleTime: 5 * 60_000 } });
  // Cached longer than the tags beside it. A heading arrives from a catalogue
  // during enrichment rather than from somebody typing, so this list moves when
  // books are added and not while one is being read.
  const classifications = useListClassifications({
    query: { staleTime: 5 * 60_000 },
  });
  // The filter panel and the selection bar both draw this one field, so they
  // are collated once here rather than twice at the two call sites.
  // `locations` is left alone: it arrives most-populated first, which answers
  // a different question. See `lib/nameOrder.ts`.
  const filed = useSortedByName(collections.data);
  return {
    locations: locations.data ?? [],
    collections: filed,
    classifications: classifications.data,
    tags: tags.data ?? [],
  };
}

/**
 * The books matching `filters`, a page at a time, and the state of the
 * request. Nothing is asked while `enabled` is false.
 */
function useBookPages(
  filters: BookFilters,
  enabled: boolean,
): Omit<
  UseLibraryResult,
  | "filters"
  | "update"
  | "offersOrigin"
  | "locations"
  | "collections"
  | "classifications"
  | "tags"
> {
  const params = { ...toParams(filters), page_size: PAGE_SIZE };

  const books = useListBooksInfinite(params, {
    query: {
      enabled,
      initialPageParam: 1,
      // Keep the current results on screen while a new query runs.
      //
      // Without this, changing the search term produces a query key with no
      // cached data, so `isPending` flips true and `data` is undefined for the
      // length of the request. The grid emptied and redrew its skeletons
      // between every debounce window, which reads as a grid of books flashing
      // up for a moment with nothing in it. The results themselves were never
      // the problem; the gap between them was.
      placeholderData: keepPreviousData,
      getNextPageParam: nextPageParam,
    },
  });

  const shelf = useMemo(() => shelfOf(books.data), [books.data]);

  return {
    books: shelf.books,
    total: shelf.total,

    // True only when there is genuinely nothing to draw. With previous results
    // held, a re-search is no longer a loading state, it is a stale one.
    isLoading: books.isPending,
    isStale: books.isFetching && !books.isFetchingNextPage && !books.isPending,
    error: books.error,
    refetch: () => void books.refetch(),

    hasMore: books.hasNextPage,
    isLoadingMore: books.isFetchingNextPage,
    loadMore: () => void books.fetchNextPage(),
  };
}

/**
 * The pages fetched so far as one list, and the match count the first one
 * reports; empty before any page has arrived.
 */
function shelfOf(data: InfiniteData<PageBookOut> | undefined): {
  books: BookOut[];
  total: number;
} {
  return {
    books: data?.pages.flatMap((page) => page.items) ?? [],
    total: data?.pages[0]?.total ?? 0,
  };
}

/**
 * Stop asking once the pages so far account for every matching row.
 *
 * Returning undefined is what tells React Query there is no next page.
 */
function nextPageParam(
  lastPage: PageBookOut,
  allPages: PageBookOut[],
): number | undefined {
  const loaded = allPages.reduce((count, page) => count + page.items.length, 0);
  return loaded < lastPage.total ? allPages.length + 1 : undefined;
}

/**
 * Covers, dense rows or metadata, remembered per mode in this browser.
 *
 * Handed to the filter panel as one value rather than as a value, a setter and a
 * flag, which is three props for one choice. `canSet` is false only while the
 * feature flags are in flight, and the panel draws the buttons disabled on it:
 * the write is refused either way, and a control that answers a press with
 * nothing teaches the reader the page lies.
 */
export function useViewChoice(): RememberedPerScope<
  CatalogueMode,
  LibraryView
> {
  return useScopedPreference(libraryViewPreference, useCatalogueScope());
}

/** Which columns the table draws, which it could draw, and how to change that. */
export interface ColumnChoice {
  /** The columns the table draws. */
  columns: readonly ColumnKey[];
  /** Every column this mode offers, whether drawn or not. */
  available: readonly ColumnKey[];
  /** Whether this already is the mode's default set, so no reset is offered. */
  isDefault: boolean;
  toggle: (key: ColumnKey) => void;
  reset: () => void;
  /** False while the mode is unsettled. See `useViewChoice`. */
  canChange: boolean;
}

/**
 * The column set for whichever reader this catalogue is being drawn for.
 *
 * **One name where the library hook offered five.** `available` and `isDefault`
 * are derived from the set and the mode, so as members of a hook that also
 * returned both they were lines a caller could have written. They are not
 * deleted: the caller that needs them is the picker, which has no mode of its
 * own, and handing it the mode so it could index a record would be making a
 * caller learn something rather than stop knowing it.
 *
 * **`reset` writes the default rather than removing the key.** Those are the
 * same operation, because the column preference clears its key on a set equal to
 * the default, and they were two exported names saying so separately.
 *
 * **`mode` below is the reading mode**, which is the household before the flags
 * land, and it is what `available` and `isDefault` are drawn from: a wrong read
 * there costs one paint.
 *
 * **Both writers take the mode they are written under rather than that one**,
 * through `setFromScope`. The gate would refuse a write in that window anyway,
 * so this is not what makes it safe today; it is what stops the gate being the
 * only thing that does. A reset computed from a stale household mode and stored
 * under the cataloguer's scope is not equal to the cataloguer's default, so it
 * would be stored rather than clear the key, and the reset control would stay
 * drawn and never reset.
 */
export function useColumnChoice(): ColumnChoice {
  const scope = useCatalogueScope();
  const remembered = useScopedPreference(libraryColumnsPreference, scope);
  const mode = scope ?? libraryColumnsPreference.whenUnknown;
  const columns = remembered.value;
  return {
    columns,
    available: AVAILABLE_COLUMNS[mode],
    isDefault: isDefaultColumns(mode, columns),
    toggle: (key) =>
      remembered.setFromScope((known) => toggledColumns(known, columns, key)),
    reset: () => remembered.setFromScope((known) => DEFAULT_COLUMNS[known]),
    canChange: remembered.canSet,
  };
}

/** Filter combinations somebody named and kept, and the two verbs for them. */
export interface SavedSearchChoice {
  searches: readonly SavedSearch[];
  save: (name: string) => void;
  remove: (id: string) => void;
}

/**
 * The saved views, kept in this browser rather than on the account.
 *
 * Takes the filters rather than reading them, because what "save" means is the
 * set currently on screen, and this hook has no view of that. The two verbs are
 * pure functions over the list applied through one write, so the rules about
 * names and the cap are testable without a browser.
 *
 * Not keyed on anything, so there is no window in which a write is refused.
 */
export function useSavedSearches(filters: BookFilters): SavedSearchChoice {
  const remembered = usePreference(savedSearchesPreference);
  const searches = remembered.value;
  return {
    searches,
    save: (name) => remembered.set(withSearchSaved(searches, name, filters)),
    remove: (id) => remembered.set(withSearchDeleted(searches, id)),
  };
}

export interface UseBookSelectionResult {
  /** Off until someone starts selecting. Off means normal navigation. */
  isSelecting: boolean;
  start: () => void;
  stop: () => void;
  selectedIds: number[];
  isSelected: (bookId: number) => boolean;
  toggle: (bookId: number) => void;
  selectAll: (bookIds: number[]) => void;
  clear: () => void;
  /** Add the copies a scanned or pasted list of codes names to the selection. */
  selectListed: (codes: string[]) => void;
  /** What the last list named, null until one answers. */
  listed: ScannedListOut | null;
  isListing: boolean;
  listError: unknown;

  apply: (ownership: OwnershipStatus) => void;
  /** Any of the other bulk verbs: tagging, status, location, collection,
   * the copy details,
   * deletion. */
  run: (action: BulkAction, value?: string | number) => void;
  isApplying: boolean;
  result: BulkResult | null;
  /** The verb `result` answers, so the line can say what it counted. */
  resultOf: BulkAction | null;
  error: unknown;
  dismissResult: () => void;
}

/**
 * Picking out several books and marking them all at once.
 *
 * Exists for one flow: import a Goodreads library, which arrives unconfirmed
 * because an export says what somebody read and not what is on their shelf,
 * then tick off the ones actually here. Doing that one book at a time across
 * a few hundred rows is not a real option.
 */
export function useBookSelection(): UseBookSelectionResult {
  const invalidate = useInvalidate();
  const toast = useToast();
  const navigate = useNavigate();
  const { t } = useTranslation();
  const [isSelecting, setIsSelecting] = useState(false);
  const [selected, setSelected] = useState<Set<number>>(new Set());

  const general = useBulkAction({
    mutation: {
      onSuccess: (result, variables) => {
        setSelected(new Set());
        // Every verb here writes several books at once: tagging, status,
        // shelf, collection and delete. The counts on the tag, shelf and
        // collection lists move with them, which is why this is the catalogue
        // and not just the grid.
        invalidate.catalogue();

        // Only the delete verb raises one, and it offers the trash rather than
        // an undo. Undoing a bulk delete means restoring each book in turn,
        // and a toast that quietly fires three hundred requests is not an
        // undo, it is a second bulk operation wearing its coat.
        if (wentToTheTrash(variables.data.action, result)) {
          toast.show({
            message: t("trash.movedCount", { count: result.updated }),
            action: {
              label: t("trash.open"),
              onClick: () => navigate("/trash"),
            },
          });
        }
      },
    },
  });

  // A list adds to the selection rather than replacing it, so a shelf can be
  // scanned in several batches. Writes nothing on the server.
  const listing = useSelectScanned({
    mutation: {
      onSuccess: (found) =>
        setSelected((current) => new Set([...current, ...found.book_ids])),
    },
  });

  const run = useCallback(
    (action: BulkAction, value?: string | number) => {
      if (selected.size === 0) return;
      general.mutate({
        data: { book_ids: [...selected], action, value: value ?? null },
      });
    },
    [general, selected],
  );

  const stop = useCallback(() => {
    setIsSelecting(false);
    setSelected(new Set());
    general.reset();
    listing.reset();
  }, [general, listing]);

  return {
    isSelecting,
    start: () => setIsSelecting(true),
    stop,
    selectedIds: [...selected],
    isSelected: (bookId) => selected.has(bookId),
    toggle: (bookId) =>
      setSelected((current) => {
        const next = new Set(current);
        if (!next.delete(bookId)) next.add(bookId);
        return next;
      }),
    // Only what is loaded: the grid pages, and claiming to select rows nobody
    // has seen would send ids the reader never looked at.
    selectAll: (bookIds) => setSelected(new Set(bookIds)),
    clear: () => setSelected(new Set()),
    selectListed: (codes) => {
      if (codes.length > 0) listing.mutate({ data: { codes } });
    },
    listed: listing.data ?? null,
    isListing: listing.isPending,
    listError: listing.error,

    // Ownership used to go to a second endpoint with an identical body and an
    // identical result. It is the same verb as the rest now.
    apply: (ownership) => run(BulkAction.set_ownership, ownership),
    run,
    isApplying: general.isPending,
    ...lastAnswer(general),
    error: general.error,
    dismissResult: () => general.reset(),
  };
}

/** Whether a bulk write moved any book to the trash, which earns a toast. */
function wentToTheTrash(action: BulkAction, result: BulkResult): boolean {
  return action === BulkAction.delete && result.updated > 0;
}

/**
 * The last bulk write's counts and the verb they answer, both null until one
 * succeeds. Narrowing on `isSuccess` is what guarantees the variables are
 * there whenever the counts are.
 */
function lastAnswer(
  bulk: ReturnType<typeof useBulkAction>,
): Pick<UseBookSelectionResult, "result" | "resultOf"> {
  return bulk.isSuccess
    ? { result: bulk.data, resultOf: bulk.variables.data.action }
    : { result: null, resultOf: null };
}

/**
 * How many overdue loans this member is being reminded about (#86).
 *
 * The in app reminder channel. Every other one pushes outward and needs
 * something the household had to obtain first, so a household with no mailbox,
 * no bot and no receiver was told nothing at all. This is the one that works on
 * a fresh install with nothing configured, which is why it ships switched on.
 *
 * Who is counted is the server's decision (`notifications.overdue_for_viewer`):
 * a member reads the loans they borrowed or lent, staff read every overdue loan
 * on their shelf, and in library mode every member reads every overdue loan in
 * the library. All three go through the Shelf, so nobody sees a private book
 * that is not theirs in any mode.
 *
 * Zero when the household switched the channel off, so the banner disappears
 * without this page having to read the admin-only settings record.
 */
export function useMyOverdue(): number {
  const query = useMyOverdueQuery({ query: { staleTime: 60_000 } });
  return query.data?.enabled ? (query.data.count ?? 0) : 0;
}

/**
 * Which reminder channels have stopped working (#82).
 *
 * **Admin only, by the endpoint rather than by a prop.** It answers 403 to
 * anybody else, so a member's query fails and this returns nothing, which is
 * the arrangement `useSettings` already has and what keeps the library page
 * from needing to know who is reading it. `retry: false` so a member costs one
 * request rather than four.
 *
 * `broken` is the server's verdict and is not recomputed here. The rules are
 * `notifications._is_broken`'s, and the evidence for them lives in the health
 * record, not in this payload.
 *
 * The record changes at most once an hour, so it is held for five minutes
 * rather than refetched on every return to the library.
 */
export function useBrokenSenders(): OverdueSender[] {
  const query = useGetSenderHealth({
    query: { retry: false, staleTime: 300_000 },
  });
  return (query.data ?? [])
    .filter((entry: SenderHealth) => entry.broken)
    .map((entry: SenderHealth) => entry.sender);
}

/**
 * What the library page says about a local vocabulary copy: `download` offers
 * one, `loading` says one is being copied, `null` draws nothing.
 */
export type VocabularyOfferState = "download" | "loading" | null;

/** The library page's offer of a local vocabulary copy, from `useVocabularyOffer`. */
export interface VocabularyOffer {
  offer: VocabularyOfferState;
  /** Puts the offer away for the whole installation. */
  dismiss: () => void;
  isDismissing: boolean;
}

/**
 * What to say to an admin about a local copy of a subject vocabulary.
 *
 * An offer stands while some vocabulary may be copied, none has been, and no
 * admin has dismissed it, which is the owner's rule of 2026-11-20: there is no
 * first run flow to offer it in, so the library says so until a copy is loaded
 * or the offer is put away. **The dismissal is a settings row**, so it holds for
 * the installation rather than for one browser.
 *
 * **Admin only, by the endpoints**, as `useBrokenSenders`: a member's 403 on the
 * list leaves no offer. The settings record is asked only once the list would
 * offer, so a member never asks for it and an installation with a copy never
 * fetches the whole record for one flag. Until it answers there is no offer,
 * so a dismissed notice never flashes on.
 *
 * **While a load runs the offer turns to `loading`**, which says so rather
 * than offering a download that has already been started: offered, it read as
 * if nothing had begun and invited a second start. A failed load is not
 * running, so it brings the offer back.
 *
 * Held for five minutes like the sender health: a download from the settings
 * section refreshes the list key itself, and a dismissal writes the settings
 * key from its answer, so the offer goes at once either way.
 */
export function useVocabularyOffer(): VocabularyOffer {
  const queryClient = useQueryClient();
  const list = useListVocabularies({
    query: { retry: false, staleTime: 300_000 },
  });
  const vocabularies = list.data ?? [];
  const copyable =
    vocabularies.some((vocabulary) => vocabulary.copyable) &&
    vocabularies.every((vocabulary) => vocabulary.fetched_at == null);
  const settings = useGetSettings({
    query: { enabled: copyable, retry: false, staleTime: 300_000 },
  });
  const mutation = useUpdateSettings({
    mutation: {
      onSuccess: (updated: SettingsOut) => {
        queryClient.setQueryData(getGetSettingsQueryKey(), updated);
      },
    },
  });
  const offered =
    copyable && settings.data?.vocabulary_offer_dismissed === false;
  return {
    offer: offered ? offerState(vocabularies) : null,
    // `mutate`, as `useSettings` saves: nothing awaits it, and a failed write
    // leaves the offer standing, which is the state the admin can retry from.
    dismiss: () =>
      mutation.mutate({ data: { vocabulary_offer_dismissed: true } }),
    isDismissing: mutation.isPending,
  };
}

/**
 * `loading` while some load is under way, which is a progress that has not
 * failed, as `useVocabularies` in the library settings polls on.
 */
function offerState(vocabularies: VocabularyOut[]): VocabularyOfferState {
  const running = vocabularies.some(
    (vocabulary) =>
      vocabulary.progress != null && vocabulary.progress.phase !== "failed",
  );
  return running ? "loading" : "download";
}

/**
 * How many books nobody has confirmed are on the shelf.
 *
 * A count, not a list: the banner only needs the number, and asking for one
 * row is the cheapest way to get the envelope's `total`.
 */
export function useUnconfirmedCount(): number {
  const query = useListBooks(
    { ownership: OwnershipStatus.unknown, page_size: 1 },
    { query: { staleTime: 30_000 } },
  );
  return query.data?.total ?? 0;
}
