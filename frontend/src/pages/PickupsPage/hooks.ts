/**
 * Data for the fetch inbox: one list, its counts, and the five verbs.
 *
 * Every verb drops every loan read (`invalidate.loans`), the list and the
 * counts among them, whichever answered: a refusal means another member
 * moved the row first and the screen is stale, and a put back or a Not found
 * moves a title's queue and the To fill list.
 */

import {
  useFillHold,
  useListFillable,
} from "../../api/generated/endpoints/holds/holds";
import {
  useCancelPickup,
  useCountPickups,
  useFetchPickup,
  useListPickups,
  usePickupNotFound,
  usePutBackPickup,
  useReadyPickup,
} from "../../api/generated/endpoints/pickups/pickups";
import {
  InboxTab,
  type FillableHoldOut,
  type HeldForOut,
  type InboxSort,
  type PickupInboxCountsOut,
  type PickupInboxEntryOut,
  type PickupOut,
} from "../../api/generated/model";
import { useInvalidate } from "../../api/invalidate";
import { PICKUP_POLL_MS } from "../../app/hooks";
import { TO_FILL, type InboxVerb, type PageTab } from "./types";

export interface UseInboxResult {
  rows: PickupInboxEntryOut[];
  counts: PickupInboxCountsOut | undefined;
  isLoading: boolean;
  error: unknown;
}

/**
 * One list in `sort`'s order (the server's default where null), and every
 * list's count. On To fill no pickup list is read: `useFillable` reads
 * that one.
 */
export function useInbox(tab: PageTab, sort: InboxSort | null): UseInboxResult {
  const listed = tab !== TO_FILL;
  const list = useListPickups(
    { tab: pickupTab(tab), sort },
    { query: { enabled: listed, refetchInterval: PICKUP_POLL_MS } },
  );
  const counts = useCountPickups({
    query: { refetchInterval: PICKUP_POLL_MS },
  });
  return {
    rows: list.data ?? [],
    counts: counts.data,
    isLoading: list.isLoading,
    error: list.error,
  };
}

export interface UseInboxActionResult {
  act: (verb: InboxVerb, pickupId: number) => void;
  /** The pickup a verb is on its way for, so its row's buttons wait. */
  pendingId: number | null;
  /** The last answer: a pickup after a verb, or null before any. */
  done: { verb: InboxVerb; pickup: PickupOut } | null;
  error: unknown;
}

/** The five verbs behind one `act`, so the row says which and the page says what came of it. */
export function useInboxAction(): UseInboxActionResult {
  const invalidate = useInvalidate();
  const settled = { onSettled: () => invalidate.loans() };
  const verbs = {
    fetch: useFetchPickup({ mutation: settled }),
    ready: useReadyPickup({ mutation: settled }),
    notFound: usePickupNotFound({ mutation: settled }),
    cancel: useCancelPickup({ mutation: settled }),
    putBack: usePutBackPickup({ mutation: settled }),
  } as const;
  return {
    act: (next, pickupId) => {
      for (const other of Object.values(verbs)) other.reset();
      verbs[next].mutate({ pickupId });
    },
    ...outcomeOf(activeVerb(verbs)),
  };
}

/** What `outcomeOf` reads of one verb's mutation. */
interface VerbState {
  isIdle: boolean;
  isPending: boolean;
  variables: { pickupId: number } | undefined;
  data: PickupOut | undefined;
  error: unknown;
}

/** The verb that is not idle, or null: `act` resets the other four, so at most one is. */
function activeVerb(
  verbs: Record<InboxVerb, VerbState>,
): [InboxVerb, VerbState] | null {
  const entries = Object.entries(verbs) as [InboxVerb, VerbState][];
  return entries.find(([, state]) => !state.isIdle) ?? null;
}

/** The page's view of the verb last sent: on its way, answered, or refused. */
function outcomeOf(
  current: [InboxVerb, VerbState] | null,
): Omit<UseInboxActionResult, "act"> {
  if (current === null) return { pendingId: null, done: null, error: null };
  const [verb, state] = current;
  return {
    pendingId: state.isPending ? (state.variables?.pickupId ?? null) : null,
    done: state.data ? { verb, pickup: state.data } : null,
    error: state.error ?? null,
  };
}

/** The pickup list a tab reads; To fill reads none, so its query waits. */
function pickupTab(tab: PageTab): InboxTab {
  return tab === TO_FILL ? InboxTab.to_fetch : tab;
}

export interface UseFillableResult {
  rows: FillableHoldOut[];
  isLoading: boolean;
  error: unknown;
}

/**
 * The To fill list (ticket 843): each title with a copy in and a patron
 * waiting, first placed first. Its tab alone mounts it, so it is read only
 * while open; polled as the other lists are, since a copy catalogued
 * elsewhere puts a title on it.
 */
export function useFillable(): UseFillableResult {
  const list = useListFillable({ query: { refetchInterval: PICKUP_POLL_MS } });
  return {
    rows: list.data ?? [],
    isLoading: list.isLoading,
    error: list.error,
  };
}

export interface UseFillActionResult {
  fill: (holdId: number) => void;
  /** The hold a Fill is on its way for, so its row's button waits. */
  pendingId: number | null;
  /** Who the copy was put aside for, once the server answered. */
  held: HeldForOut | null;
  error: unknown;
}

/**
 * Fill: put a copy in aside for the first in a title's queue. Drops every loan
 * read (`invalidate.loans`), whichever way it answered: the To fill list, the
 * queue, the inbox and the Desk count all move, and a refusal means another
 * member filled or cancelled it first.
 */
export function useFillAction(): UseFillActionResult {
  const invalidate = useInvalidate();
  const mutation = useFillHold({
    mutation: { onSettled: () => invalidate.loans() },
  });
  return {
    fill: (holdId) => mutation.mutate({ holdId }),
    pendingId: mutation.isPending ? (mutation.variables?.holdId ?? null) : null,
    held: mutation.data ?? null,
    error: mutation.error,
  };
}
