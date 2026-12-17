/**
 * Data for the stocktake: the shelves to check, the walks still open, one
 * walk's report, the scans on their way to it, and the copies a search ticks.
 */

import { useEffect, useEffectEvent, useRef, useState } from "react";

import { useQueryClient } from "@tanstack/react-query";

import { useListLocations } from "../../api/generated/endpoints/books/books";
import { useListCollections } from "../../api/generated/endpoints/collections/collections";
import { useReturnLoan } from "../../api/generated/endpoints/loans/loans";
import {
  getGetStocktakeQueryKey,
  getListOpenStocktakesQueryKey,
  getSearchStocktakeCopiesQueryKey,
  useAddSightings,
  useCloseStocktake,
  useGetStocktake,
  useListOpenStocktakes,
  useSearchStocktakeCopies,
  useStartStocktake,
  useTickStocktakeCopy,
} from "../../api/generated/endpoints/stocktakes/stocktakes";
import type {
  CollectionOut,
  LocationOut,
  ReturnedLoanOut,
  StocktakeCandidateOut,
  StocktakeOut,
  StocktakeSightingIn,
  StocktakeStartedOut,
} from "../../api/generated/model";
import { invalidateWith } from "../../api/invalidate";
import { ApiError } from "../../api/mutator";

/** The most scans one push carries: `StocktakeSightingsIn.sightings`' cap. */
export const BATCH_MAX = 200;

/** The shelf a walk starts from: a location, or a collection by its id. */
export type ShelfChoice = { location: string } | { collection_id: number };

export interface UseStocktakeChoiceResult {
  locations: LocationOut[] | undefined;
  /** The collections this member may be told of (ticket 824 phase 4). */
  collections: CollectionOut[] | undefined;
  /** The walks this member, or this station, left open. */
  open: StocktakeStartedOut[];
  start: (shelf: ShelfChoice) => void;
  isStarting: boolean;
  startError: unknown;
}

/** The shelves to pick from and the open walks to carry on, and starting one. */
export function useStocktakeChoice(
  onStarted: (id: number) => void,
): UseStocktakeChoiceResult {
  const queryClient = useQueryClient();
  const locations = useListLocations({ query: { staleTime: 5 * 60_000 } });
  const collections = useListCollections({ query: { staleTime: 5 * 60_000 } });
  const open = useListOpenStocktakes();
  const starting = useStartStocktake({
    mutation: {
      onSuccess: (started) => {
        // The answer is the walk's first read, so opening it asks nothing.
        queryClient.setQueryData(getGetStocktakeQueryKey(started.id), started);
        void queryClient.invalidateQueries({
          queryKey: getListOpenStocktakesQueryKey(),
        });
        onStarted(started.id);
      },
    },
  });
  return {
    locations: locations.data,
    collections: collections.data,
    open: open.data ?? [],
    start: (shelf) => starting.mutate({ data: shelf }),
    isStarting: starting.isPending,
    startError: starting.error,
  };
}

export interface UseStocktakeResult {
  /** The walk as last read; undefined until the first read answers. */
  walk: StocktakeOut | undefined;
  isLoading: boolean;
  error: unknown;
  /** Read the walk again, after a refusal or a close made elsewhere. */
  reread: () => void;
}

/** One walk, open with its live report or closed with its frozen one. */
export function useStocktake(id: number): UseStocktakeResult {
  const stocktake = useGetStocktake(id);
  return {
    walk: stocktake.data,
    isLoading: stocktake.isLoading,
    error: stocktake.error,
    reread: () => void stocktake.refetch(),
  };
}

export interface UseCloseResult {
  close: () => void;
  isClosing: boolean;
  error: unknown;
}

/**
 * Closing a walk: the answer is the frozen report, which replaces the live one.
 *
 * A refused close reads the walk again, so one closed on another device is
 * drawn closed rather than offering a Close that can never succeed.
 */
export function useCloseWalk(id: number): UseCloseResult {
  const queryClient = useQueryClient();
  const closing = useCloseStocktake({
    mutation: {
      onSuccess: (closed: StocktakeOut) => {
        queryClient.setQueryData(getGetStocktakeQueryKey(id), closed);
        void queryClient.invalidateQueries({
          queryKey: getListOpenStocktakesQueryKey(),
        });
      },
      onError: () =>
        void queryClient.invalidateQueries({
          queryKey: getGetStocktakeQueryKey(id),
        }),
    },
  });
  return {
    close: () => closing.mutate({ stocktakeId: id }),
    isClosing: closing.isPending,
    error: closing.error,
  };
}

/** The fewest characters a search sends: `GET /api/stocktakes/{id}/copies`' floor. */
export const SEARCH_MIN = 2;

export interface UseCopySearchResult {
  /** Search the walk's owned copies by title, author or ISBN. */
  search: (text: string) => void;
  /** The copies found; undefined before a search, or while it is out. */
  found: StocktakeCandidateOut[] | undefined;
  isSearching: boolean;
  searchError: unknown;
  /** Tick one found copy as seen here. */
  tick: (bookId: number) => void;
  /** The copy whose tick is out; null when none is. */
  ticking: number | null;
  /** The copies ticked since the walk was drawn. */
  ticked: ReadonlySet<number>;
  tickError: unknown;
}

/**
 * Finding a copy that carries no code, and ticking the one in hand.
 *
 * **A tick is sent at once rather than queued with the scans**: a search needs
 * the server, so a walker offline has no copy to choose. The server numbers an
 * owned copy that has no number (owner, Q98 of ticket 830), so the copy scans
 * on the next walk; the report is read again to show it found.
 */
export function useCopySearch(stocktakeId: number): UseCopySearchResult {
  const queryClient = useQueryClient();
  const [text, setText] = useState("");
  const [ticked, setTicked] = useState<ReadonlySet<number>>(new Set());
  const found = useSearchStocktakeCopies(
    stocktakeId,
    { q: text },
    { query: { enabled: text.length >= SEARCH_MIN } },
  );
  const ticking = useTickStocktakeCopy({
    mutation: {
      onSuccess: (_, { data }) => {
        setTicked((before) => new Set(before).add(data.book_id));
        void queryClient.invalidateQueries({
          queryKey: getGetStocktakeQueryKey(stocktakeId),
        });
        // The tick may have numbered the copy, and its number is what the
        // walker pencils in; a cached search would still say it has none.
        void queryClient.invalidateQueries({
          queryKey: getSearchStocktakeCopiesQueryKey(stocktakeId),
        });
        // A number written to `books` is the book's own: its record, its
        // copies and the label plan that prints it would still say it has none.
        invalidateWith(queryClient).book(data.book_id);
      },
    },
  });
  return {
    search: (typed) => setText(typed.trim()),
    found: text.length >= SEARCH_MIN ? found.data : undefined,
    isSearching: found.isFetching,
    searchError: found.error,
    tick: (bookId) =>
      ticking.mutate({
        stocktakeId,
        data: {
          book_id: bookId,
          seen_at: new Date().toISOString(),
          client_id: clientId(),
        },
      }),
    ticking: ticking.isPending
      ? (ticking.variables?.data.book_id ?? null)
      : null,
    ticked,
    tickError: ticking.error,
  };
}

export interface UseReturnNowResult {
  /** Return the loan the walk saw this copy out on. */
  returnNow: (copy: { book_id: number; loan_id: number }) => void;
  /** The copy whose return is out; null when none is. */
  returning: number | null;
  /**
   * The copies returned from this screen, by id, each true where the return
   * put it aside for a hold, so the walker takes it to the hold desk.
   */
  returned: ReadonlyMap<number, boolean>;
  error: unknown;
}

/**
 * The one click beside a copy seen while out (ticket 866, owner Q399): the
 * return of the very loan the walk saw, by its id, never the desk's return of
 * whatever is open on the copy when it is pressed. A loan since returned, or
 * replaced by another patron's, is refused rather than returned. `returned` is
 * for a closed walk, whose frozen list keeps naming the copy; `onChanged`
 * reads the walk again, which drops a closed loan's button.
 */
export function useReturnNow(onChanged: () => void): UseReturnNowResult {
  const queryClient = useQueryClient();
  const [returned, setReturned] = useState<ReadonlyMap<number, boolean>>(
    new Map(),
  );
  const [returning, setReturning] = useState<number | null>(null);
  const returnLoan = useReturnLoan({
    mutation: {
      onSuccess: (loan: ReturnedLoanOut) => {
        setReturned((before) => new Map(before).set(loan.book_id, loan.held));
        invalidateWith(queryClient).loans();
        invalidateWith(queryClient).book(loan.book_id);
      },
      onSettled: () => {
        setReturning(null);
        onChanged();
      },
    },
  });
  return {
    returnNow: (copy) => {
      setReturning(copy.book_id);
      returnLoan.mutate({ loanId: copy.loan_id });
    },
    returning,
    returned,
    error: returnLoan.error,
  };
}

/** Why the walk stopped taking scans, and how many it never recorded. */
export interface Refusal {
  why: "closed" | "full" | "gone" | "refused";
  /** The scans dropped unsent, every refusal since the walk was drawn. */
  dropped: number;
}

export interface UseSightingsResult {
  /** Take one scanned code: it is sent with the next push. */
  scan: (code: string) => void;
  /** Push what waits, after a push failed. */
  sendAgain: () => void;
  /** Scans taken and not yet acknowledged. */
  waiting: number;
  /** How many scans the server holds, once a push has said; null before. */
  recorded: number | null;
  /** Why the last push failed, when trying again may help; null otherwise. */
  error: unknown;
  /** A refusal that will not change; null until one. */
  refused: Refusal | null;
}

/**
 * The scans of one walk, sent in batches.
 *
 * **One push at a time, and every scan taken during it goes in the next**, so
 * a wedge typing a code a second makes a request per round trip rather than
 * per code. **Each scan gets its `client_id` when it is taken and keeps it**,
 * so a push that failed after the server stored it is sent again unchanged
 * and the server drops the repeat rather than counting a copy twice.
 *
 * **What waits is kept in this browser** (`UNSENT_KEY`) and sent when the walk
 * is drawn again, so a reload, a strip link or a closed tab loses no scan.
 *
 * A failed push stops the sending until the next scan or `sendAgain`. **A
 * refusal that will not change** (the walk closed elsewhere, full, or gone)
 * drops what waits and says so: asked again it answers the same, and the
 * scans kept would hold Close shut for ever.
 */
export function useSightings(stocktakeId: number): UseSightingsResult {
  const queryClient = useQueryClient();
  const { mutate } = useAddSightings();
  const [kept] = useState(() => readUnsent(stocktakeId));
  const queue = useRef(kept);
  const sending = useRef(false);
  const [waiting, setWaiting] = useState(kept.length);
  const [recorded, setRecorded] = useState<number | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [refused, setRefused] = useState<Refusal | null>(null);

  function settle(next: StocktakeSightingIn[]) {
    queue.current = next;
    keepUnsent(stocktakeId, next);
    setWaiting(next.length);
  }

  function reread() {
    void queryClient.invalidateQueries({
      queryKey: getGetStocktakeQueryKey(stocktakeId),
    });
  }

  function refuse(why: Refusal["why"]) {
    const dropped = queue.current.length;
    setRefused((before) => ({
      why,
      dropped: (before?.dropped ?? 0) + dropped,
    }));
    setError(null);
    settle([]);
    // A walk closed elsewhere is drawn closed, with its frozen report.
    reread();
  }

  function flush() {
    if (sending.current || queue.current.length === 0) return;
    const batch = queue.current.slice(0, BATCH_MAX);
    sending.current = true;
    mutate(
      { stocktakeId, data: { sightings: batch } },
      {
        onSuccess: (pushed) => {
          sending.current = false;
          settle(queue.current.slice(batch.length));
          setRecorded(pushed.sightings);
          setError(null);
          reread();
          flush();
        },
        onError: (failure) => {
          sending.current = false;
          const why = permanently(failure);
          if (why === null) setError(failure);
          else refuse(why);
        },
      },
    );
  }

  // What a reload or a strip link left waiting goes as the walk is drawn, once:
  // `flush` is a new closure each render, so as a dependency it would push on
  // every render; as an effect event it is read fresh and not depended on.
  // Every later push is started by a scan or by `sendAgain`.
  const pushWaiting = useEffectEvent(flush);
  useEffect(() => {
    pushWaiting();
  }, []);

  return {
    scan: (code) => {
      settle([
        ...queue.current,
        {
          scanned: code,
          seen_at: new Date().toISOString(),
          client_id: clientId(),
        },
      ]);
      flush();
    },
    sendAgain: flush,
    waiting,
    recorded,
    error,
    refused,
  };
}

/**
 * Why a failed push will fail the same way however often it is sent, or null
 * when sending it again may succeed.
 *
 * A 422 is a batch the server will never take, and an `ApiError` the server
 * answered; a lost connection or a 5xx is worth another try.
 */
function permanently(failure: unknown): Refusal["why"] | null {
  if (!(failure instanceof ApiError)) return null;
  if (failure.status === 404) return "gone";
  if (failure.status === 409)
    return failure.code === STOCKTAKE_FULL ? "full" : "closed";
  return failure.status === 422 ? "refused" : null;
}

/** The `detail.code` of the 409 a full walk answers (`routers/stocktakes.py`). */
const STOCKTAKE_FULL = "full";

/**
 * Where the unsent scans of every walk wait across a reload: one key holding a
 * record of walk id to scans, in this browser alone.
 *
 * **Not a preference** (`lib/preference.ts`): it is work in flight rather than
 * a choice, and it is read once, as the walk is drawn, rather than subscribed
 * to. A browser that refuses storage keeps the scans for the page's life, as
 * before; every read and write below is in a `try` for that reason.
 */
const UNSENT_KEY = "endpaper.stocktake-unsent";

type Unsent = Record<string, StocktakeSightingIn[]>;

function readAllUnsent(): Unsent {
  try {
    const stored: unknown = JSON.parse(
      localStorage.getItem(UNSENT_KEY) ?? "{}",
    );
    return isRecord(stored) ? (stored as Unsent) : {};
  } catch {
    return {};
  }
}

function readUnsent(stocktakeId: number): StocktakeSightingIn[] {
  const kept: unknown = readAllUnsent()[String(stocktakeId)];
  return Array.isArray(kept) ? kept.filter(isSighting) : [];
}

function keepUnsent(stocktakeId: number, queue: StocktakeSightingIn[]): void {
  const all = readAllUnsent();
  if (queue.length > 0) all[String(stocktakeId)] = queue;
  else delete all[String(stocktakeId)];
  try {
    if (Object.keys(all).length === 0) localStorage.removeItem(UNSENT_KEY);
    else localStorage.setItem(UNSENT_KEY, JSON.stringify(all));
  } catch {
    // Kept in memory alone: the scans still go while the page stays open.
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** A stored scan this version can send, so a stale or edited entry is skipped. */
function isSighting(value: unknown): value is StocktakeSightingIn {
  if (!isRecord(value)) return false;
  return [value.scanned, value.seen_at, value.client_id].every(
    (field) => typeof field === "string",
  );
}

/**
 * A fresh id for one scan, 32 hex characters.
 *
 * From `getRandomValues` rather than `randomUUID`, which a browser offers on
 * HTTPS alone, and a member's own session may be plain HTTP on a home network.
 */
function clientId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join(
    "",
  );
}
