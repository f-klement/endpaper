/**
 * Data access for the Lending route.
 *
 * Running the overdue digest by hand, the standing record of what each
 * channel last did, the circulation desk's policy and its statistics, the loan
 * terms each patron category borrows under and each collection lends under,
 * the library's Readium LCP servers and its OpenAthens connector. The
 * settings the cards read and write are the shared admin record, which stays
 * in the settings root's `hooks.ts` because four routes need it.
 */

import { useState } from "react";

import {
  keepPreviousData,
  useQueries,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";

import { useListCollections } from "../../../api/generated/endpoints/collections/collections";
import { useListCategories } from "../../../api/generated/endpoints/fees/fees";
import {
  getGetCategoryTermsQueryKey,
  getGetCategoryTermsQueryOptions,
  getGetCategoryTermsUrl,
  getGetCellTermsQueryOptions,
  getGetCirculationQueryKey,
  getGetCirculationStatisticsQueryKey,
  getGetCollectionTermsQueryOptions,
  getGetCollectionTermsUrl,
  getGetMemberCategoryQueryKey,
  useDeleteCategoryTerms,
  useDeleteCellTerms,
  useDeleteCollectionTerms,
  useGetCirculation,
  useGetCirculationStatistics,
  useGetMemberCategory,
  useNotifyOverdue,
  usePruneLoans,
  usePutCategoryTerms,
  usePutCellTerms,
  usePutCollectionTerms,
  usePutLoanRule,
  usePutMemberCategory,
  usePutRetention,
} from "../../../api/generated/endpoints/loans/loans";
import {
  getGetSenderHealthQueryKey,
  useGetSenderHealth,
} from "../../../api/generated/endpoints/settings/settings";
import {
  getGetLcpSettingsQueryKey,
  useGetLcpSettings,
  useSetLcpSettings,
  useTestLcpServers,
} from "../../../api/generated/endpoints/lcp/lcp";
import {
  getGetOpenathensSettingsQueryKey,
  useGetOpenathensSettings,
  useSetOpenathensSettings,
} from "../../../api/generated/endpoints/openathens/openathens";
import { useStaffActions } from "../../../api/generated/endpoints/patrons/patrons";
import { ApiError } from "../../../api/mutator";
import type {
  CategoryTermsOut,
  CirculationOut,
  CirculationStatisticsOut,
  CollectionOut,
  MemberCategory,
  PatronCategoryOut,
  LcpProbeOut,
  LcpProbeOutOutcome,
  LcpSettingsIn,
  LcpSettingsOut,
  LoanRuleIn,
  OpenAthensSettingsIn,
  OpenAthensSettingsOut,
  OverdueNotifyResult,
  PruneOut,
  OverdueSender,
  SenderHealth,
  ShelfTermsIn,
  ShelfTermsOut,
  StaffActionOut,
  TermsKeyOut,
} from "../../../api/generated/model";

export interface UseOverdueDigestResult {
  /** What the last run by hand reported, until the button is pressed again. */
  result: OverdueNotifyResult | null;
  send: () => void;
  isSending: boolean;
  error: unknown;
}

/**
 * Running the overdue digest by hand.
 *
 * The whole reason the endpoint exists: a webhook that only fires on an hourly
 * timer is a webhook nobody can tell they configured correctly. It reports
 * what it sent rather than "done", because "nothing is overdue" and "the
 * receiver refused it" are different answers and both look like silence.
 *
 * The result is held here rather than read from `mutation.data` at the call
 * site so the count survives the button being pressed again.
 */
export function useOverdueDigest(): UseOverdueDigestResult {
  const queryClient = useQueryClient();
  const [result, setResult] = useState<OverdueNotifyResult | null>(null);

  const mutation = useNotifyOverdue({
    mutation: {
      onSuccess: (data: OverdueNotifyResult) => {
        setResult(data);
        // A manual run records itself, exactly as a tick does, so the lines
        // under each channel are stale the instant this returns. Dropped
        // rather than patched: the record carries a failure count and a start
        // date this response does not.
        void queryClient.invalidateQueries({
          queryKey: getGetSenderHealthQueryKey(),
        });
      },
    },
  });

  return {
    result,
    // `mutate`, not `mutateAsync`: nothing awaits it, and a rejected promise
    // nobody holds is an unhandled rejection. The failure renders from `error`.
    send: () => {
      setResult(null);
      mutation.mutate();
    },
    isSending: mutation.isPending,
    error: mutation.error,
  };
}

/**
 * What each switched-on channel last did, keyed by sender (#82).
 *
 * A map rather than the list the server sends, because every consumer asks
 * about one channel beside the fields that configure it. A channel that is off
 * is absent, which is what makes `SenderHealthLine` render nothing for it
 * without a second flag saying so.
 *
 * Empty while it loads and empty for a member, whose request is refused. That
 * is the same arrangement `useSettings` has, and this page is admin only
 * anyway; the fallback exists because the two requests do not land together.
 */
export function useSenderHealth(): Partial<
  Record<OverdueSender, SenderHealth>
> {
  const query = useGetSenderHealth({ query: { retry: false } });
  return Object.fromEntries(
    (query.data ?? []).map((entry: SenderHealth) => [entry.sender, entry]),
  );
}

export interface UseCirculationResult {
  policy: CirculationOut | undefined;
  saveRule: (rule: LoanRuleIn) => void;
  /** `confirmCount` is the count the admin was shown; see `RetentionIn`. */
  saveRetention: (days: number | null, confirmCount?: number) => void;
  prune: () => void;
  pruned: PruneOut | null;
  isSaving: boolean;
  /** The last write's error, a retention awaiting its count included. */
  error: unknown;
}

/**
 * The loan rule and how long returned loans are kept, read and written.
 *
 * Every write answers with the whole policy, which replaces the query's copy
 * rather than refetching it.
 */
export function useCirculation(): UseCirculationResult {
  const queryClient = useQueryClient();
  // A member's request is refused, so a retry only repeats the refusal, as
  // `useSenderHealth` says.
  const query = useGetCirculation({ query: { retry: false } });
  const [pruned, setPruned] = useState<PruneOut | null>(null);
  const store = {
    mutation: {
      onSuccess: (policy: CirculationOut) =>
        queryClient.setQueryData(getGetCirculationQueryKey(), policy),
    },
  };
  const rule = usePutLoanRule({
    mutation: {
      onSuccess: (policy: CirculationOut) => {
        store.mutation.onSuccess(policy);
        // A key without terms of its own answers with what it falls back to, the
        // default last, so every key's copy may now show terms the desk no
        // longer lends under.
        dropEveryTerms(queryClient);
      },
    },
  });
  const retention = usePutRetention(store);
  const pruning = usePruneLoans({
    mutation: {
      onSuccess: (result) => {
        setPruned(result);
        void queryClient.invalidateQueries({
          queryKey: getGetCirculationQueryKey(),
        });
        // A prune is what writes the counts, so every year's copy is stale.
        void queryClient.invalidateQueries({
          queryKey: getGetCirculationStatisticsQueryKey(),
        });
      },
    },
  });
  const writes = [rule, retention, pruning];

  return {
    policy: query.data,
    saveRule: (data) => rule.mutate({ data }),
    saveRetention: (days, confirmCount) =>
      retention.mutate({ data: { days, confirm_count: confirmCount ?? null } }),
    prune: () => pruning.mutate(),
    pruned,
    isSaving: writes.some((write) => write.isPending),
    error: writes.find((write) => write.error)?.error ?? null,
  };
}

export interface UseCirculationStatisticsResult {
  statistics: CirculationStatisticsOut | undefined;
  error: unknown;
  /** Read another counted year; the server reads the newest until one is picked. */
  showYear: (year: number) => void;
}

/** The monthly counts deleted loans left behind, one year at a time. Admin only. */
export function useCirculationStatistics(): UseCirculationStatisticsResult {
  const [year, setYear] = useState<number | undefined>(undefined);
  // Refused to a member, so a retry only repeats the refusal, as above.
  const query = useGetCirculationStatistics(
    year === undefined ? undefined : { year },
    { query: { retry: false } },
  );
  return { statistics: query.data, error: query.error, showYear: setYear };
}

/** Callbacks one row of the terms screen passes, so its refusal stays beside it. */
export interface TermsCallbacks {
  onSuccess: () => void;
  onError: (error: unknown) => void;
}

/** One current category and the terms it borrows under, once they have loaded. */
export interface CategoryTermsRow {
  category: PatronCategoryOut;
  terms: CategoryTermsOut | undefined;
}

export interface UseLoanTermsResult {
  /** Every category not retired, in the server's order. */
  rows: CategoryTermsRow[];
  /** The category list has answered; before that `rows` is empty for want of an answer, not of categories. */
  loaded: boolean;
  memberCategory: MemberCategory | undefined;
  /** Give a category terms of its own, or replace them. */
  saveTerms: (
    categoryId: number,
    rule: LoanRuleIn,
    callbacks: TermsCallbacks,
  ) => void;
  /** Return a category to the default terms. */
  clearTerms: (categoryId: number, callbacks: TermsCallbacks) => void;
  /** Name the category members borrow under, or null for the default. */
  nameMemberCategory: (
    categoryId: number | null,
    callbacks: TermsCallbacks,
  ) => void;
  isSaving: boolean;
  error: unknown;
}

/**
 * The key prefixes the terms share; the generated keys are one string each. A
 * cell's path is under its category's, so the category prefix covers cells too.
 */
const CATEGORY_TERMS_PREFIX = getGetCategoryTermsUrl(0).replace(/0$/, "");
const COLLECTION_TERMS_PREFIX = getGetCollectionTermsUrl(0).replace(/0$/, "");

/** Drop every query whose key is a path `matches` accepts. */
function dropPaths(
  queryClient: QueryClient,
  matches: (path: string) => boolean,
): void {
  void queryClient.invalidateQueries({
    predicate: (query) => {
      const [head] = query.queryKey;
      return typeof head === "string" && matches(head);
    },
  });
}

/**
 * Drop every key's terms: a category's, a collection's and a cell's. The default
 * rule is the last fallback of each, so any of them may now draw stale terms.
 */
function dropEveryTerms(queryClient: QueryClient): void {
  dropPaths(
    queryClient,
    (path) =>
      path.startsWith(CATEGORY_TERMS_PREFIX) ||
      path.startsWith(COLLECTION_TERMS_PREFIX),
  );
}

/**
 * Drop every collection's and cell's terms, not a category's alone: a cell falls
 * back to its collection and then to its category, so a write to either moves
 * what an unset cell reads (`circulation._precedence`).
 */
function dropShelfTerms(queryClient: QueryClient): void {
  dropPaths(
    queryClient,
    (path) =>
      path.startsWith(COLLECTION_TERMS_PREFIX) ||
      (path.startsWith(CATEGORY_TERMS_PREFIX) &&
        path.includes("/collections/")),
  );
}

/**
 * The loan terms each patron category borrows under, and the category members
 * borrow under, read and written. Library mode and admin only, so `enabled`
 * is the caller's word that both hold: every route answers a household 404.
 *
 * One request per category rather than a list route: the screen reads at most
 * a few dozen categories, and each answer is the row the server already says
 * which terms apply to, its own or the default (`CategoryTermsOut`).
 */
export function useLoanTerms(enabled: boolean): UseLoanTermsResult {
  const queryClient = useQueryClient();
  // Refused to a member, so a retry only repeats the refusal, as above.
  const listed = useListCategories({ query: { enabled, retry: false } });
  const current = (listed.data ?? []).filter(
    (category) => category.retired_at == null,
  );
  const terms = useQueries({
    queries: current.map((category) =>
      getGetCategoryTermsQueryOptions(category.id, {
        query: { enabled, retry: false },
      }),
    ),
  });
  const member = useGetMemberCategory({ query: { enabled, retry: false } });

  const put = usePutCategoryTerms({
    mutation: {
      onSuccess: (answer: CategoryTermsOut) => {
        queryClient.setQueryData(
          getGetCategoryTermsQueryKey(answer.category_id),
          answer,
        );
        dropShelfTerms(queryClient);
      },
      // Lost to another write of the category: read what won, so the row
      // shows it and Clear appears where a row now exists.
      onError: (error, { categoryId }) => {
        if (changedMeanwhile(error)) {
          void queryClient.invalidateQueries({
            queryKey: getGetCategoryTermsQueryKey(categoryId),
          });
        }
      },
    },
  });
  // A 204 carries no row, so the default the category now reads is fetched.
  const clear = useDeleteCategoryTerms({
    mutation: {
      onSuccess: (_, { categoryId }) => {
        void queryClient.invalidateQueries({
          queryKey: getGetCategoryTermsQueryKey(categoryId),
        });
        dropShelfTerms(queryClient);
      },
    },
  });
  const naming = usePutMemberCategory({
    mutation: {
      onSuccess: (answer: MemberCategory) =>
        queryClient.setQueryData(getGetMemberCategoryQueryKey(), answer),
    },
  });
  const writes = [put, clear, naming];

  return {
    rows: current.map((category, index) => ({
      category,
      terms: terms[index]?.data,
    })),
    loaded: listed.data !== undefined,
    memberCategory: member.data,
    saveTerms: (categoryId, data, callbacks) =>
      put.mutate({ categoryId, data }, callbacks),
    clearTerms: (categoryId, callbacks) =>
      clear.mutate({ categoryId }, callbacks),
    nameMemberCategory: (categoryId, callbacks) =>
      naming.mutate({ data: { category_id: categoryId } }, callbacks),
    isSaving: writes.some((write) => write.isPending),
    error:
      listed.error ??
      member.error ??
      terms.find((query) => query.error)?.error ??
      null,
  };
}

export interface UseLcpSettingsResult {
  /** Undefined while it loads, outside library mode, and on a refusal, which `error` then carries. */
  settings: LcpSettingsOut | undefined;
  save: (data: LcpSettingsIn) => void;
  /** Ask each configured server a private question. */
  test: () => void;
  /** How the last test went, until the settings are saved or tested again. */
  outcome: LcpProbeOutOutcome | null;
  isSaving: boolean;
  isTesting: boolean;
  /** The read's error, else the last save's or test's. */
  error: unknown;
}

/**
 * The library's Readium LCP servers, read, written and tested. Experimental.
 *
 * **Asked only in library mode**: every LCP route answers 404 in a household,
 * so a request there would only draw a refusal. A save answers with the
 * settings as stored, which replace the query's copy, and clears the last
 * test's outcome, since that was about the servers as they were.
 */
export function useLcpSettings(libraryMode: boolean): UseLcpSettingsResult {
  const queryClient = useQueryClient();
  const query = useGetLcpSettings({
    query: { enabled: libraryMode, retry: false },
  });
  const [outcome, setOutcome] = useState<LcpProbeOutOutcome | null>(null);
  const saving = useSetLcpSettings({
    mutation: {
      onSuccess: (stored: LcpSettingsOut) => {
        setOutcome(null);
        queryClient.setQueryData(getGetLcpSettingsQueryKey(), stored);
      },
    },
  });
  const testing = useTestLcpServers({
    mutation: { onSuccess: (probe: LcpProbeOut) => setOutcome(probe.outcome) },
  });
  const writes = [saving, testing];

  return {
    settings: libraryMode ? query.data : undefined,
    save: (data) => saving.mutate({ data }),
    test: () => {
      setOutcome(null);
      testing.mutate();
    },
    outcome,
    isSaving: saving.isPending,
    isTesting: testing.isPending,
    error:
      (libraryMode ? query.error : null) ??
      writes.find((write) => write.error)?.error ??
      null,
  };
}

/** One key of the terms on a collection: the collection alone, or a category on it. */
export interface ShelfKey {
  collectionId: number;
  /** Null for the collection's own terms, whoever borrows. */
  categoryId: number | null;
}

export interface UseShelfTermsResult {
  /** Every collection the admin may be told of, in the server's order. */
  collections: CollectionOut[];
  /** Every category not retired: the columns of the cells. */
  categories: PatronCategoryOut[];
  /** Both lists have answered; before that, empty lists mean no answer yet. */
  loaded: boolean;
  /**
   * What one key reads: its own terms, or the terms a loan falls back to and
   * the key they come from. Undefined until the answers it needs have come.
   */
  answer: (key: ShelfKey) => ShelfTermsOut | undefined;
  /** Give a key terms of its own, or replace them. */
  saveTerms: (
    key: ShelfKey,
    rule: ShelfTermsIn,
    callbacks: TermsCallbacks,
  ) => void;
  /** Return a key to what it falls back to: one DELETE. */
  clearTerms: (key: ShelfKey, callbacks: TermsCallbacks) => void;
  isSaving: boolean;
  error: unknown;
}

/** The default terms' key, where a fallback reaches them. */
const DEFAULT_KEY: TermsKeyOut = { category_id: null, collection_id: null };

/** A key's own row among those `GET /circulation` lists, if it has one. */
function ownRow(
  policy: CirculationOut,
  collectionId: number,
  categoryId: number | null,
): ShelfTermsOut | undefined {
  return [...policy.collections, ...policy.cells].find(
    (row) =>
      row.collection_id === collectionId && row.category_id === categoryId,
  );
}

/** The item half of a rule: what a key naming a collection carries (Q194). */
function itemHalf(rule: LoanRuleIn): ShelfTermsIn {
  return {
    loan_period_days: rule.loan_period_days,
    renewals_allowed: rule.renewals_allowed,
    renew_not_before_days: rule.renew_not_before_days ?? null,
  };
}

/**
 * Where an unset cell falls back before the default: the collection's own
 * terms for every borrower, then the category's own. Null where neither has
 * any, undefined while the category's answer is out.
 */
function cellFallback(
  { collectionId, categoryId }: ShelfKey & { categoryId: number },
  policy: CirculationOut,
  category: CategoryTermsOut | undefined,
): Pick<ShelfTermsOut, "rule" | "source"> | null | undefined {
  const shelf = ownRow(policy, collectionId, null);
  if (shelf !== undefined) {
    return {
      rule: shelf.rule,
      source: { category_id: null, collection_id: collectionId },
    };
  }
  if (category === undefined) return undefined;
  return category.own
    ? {
        rule: itemHalf(category.rule),
        source: { category_id: categoryId, collection_id: null },
      }
    : null;
}

/**
 * What one key reads, worked out from the answers the grid already holds, in
 * `circulation._precedence`'s order: the key's own row, the collection's for
 * every borrower, the category's own, the default. **That order is the
 * server's and is mirrored here**, so the grid can say what every cell lends
 * under without one request per cell; an opened key asks the server
 * (`useShelfKey`), whose answer is the word that counts. The default reads
 * as `DEFAULT_KEY` whether a row holds it or the built in terms do:
 * `GET /circulation` answers the terms, not which.
 */
function shelfAnswer(
  key: ShelfKey,
  policy: CirculationOut,
  category: CategoryTermsOut | undefined,
): ShelfTermsOut | undefined {
  const own = ownRow(policy, key.collectionId, key.categoryId);
  if (own !== undefined) return own;
  const fallback =
    key.categoryId === null
      ? null
      : cellFallback({ ...key, categoryId: key.categoryId }, policy, category);
  if (fallback === undefined) return undefined;
  return {
    collection_id: key.collectionId,
    category_id: key.categoryId,
    own: false,
    ...(fallback ?? { rule: itemHalf(policy.rule), source: DEFAULT_KEY }),
  };
}

/** Whether a terms write lost to another write of its key (routers/loans.py). */
function changedMeanwhile(error: unknown): boolean {
  return error instanceof ApiError && error.code === "terms_changed_meanwhile";
}

/**
 * The loan terms per collection and per category on a collection (848), read
 * and written. Library mode and admin only, as `useLoanTerms`.
 *
 * **No request per collection or per cell**: `GET /circulation` lists every
 * key naming a collection that has terms of its own and the default, and each
 * category's own terms are the requests `useLoanTerms` already makes, shared
 * through the cache. What an unset key falls back to is `shelfAnswer`'s.
 */
export function useShelfTerms(enabled: boolean): UseShelfTermsResult {
  const reads = useShelfReads(enabled);
  const writes = useShelfWrites();
  const pending = Object.values(writes);

  return {
    collections: reads.collections.data ?? [],
    categories: reads.current,
    loaded:
      reads.collections.data !== undefined &&
      reads.categories.data !== undefined,
    answer: (key) => answerFrom(reads, key),
    saveTerms: (key, data, callbacks) =>
      saveShelfTerms(writes, key, data, callbacks),
    clearTerms: (key, callbacks) => clearShelfTerms(writes, key, callbacks),
    isSaving: pending.some((write) => write.isPending),
    error: firstShelfError(reads),
  };
}

/** Every answer the grid reads; the categories retired are left out. */
function useShelfReads(enabled: boolean) {
  // Refused to a member, so a retry only repeats the refusal, as above.
  const collections = useListCollections({ query: { enabled, retry: false } });
  const categories = useListCategories({ query: { enabled, retry: false } });
  const circulation = useGetCirculation({ query: { enabled, retry: false } });
  const current = (categories.data ?? []).filter(
    (category) => category.retired_at == null,
  );
  const categoryTerms = useQueries({
    queries: current.map((category) =>
      getGetCategoryTermsQueryOptions(category.id, {
        query: { enabled, retry: false },
      }),
    ),
  });
  return { collections, categories, circulation, current, categoryTerms };
}

type ShelfReads = ReturnType<typeof useShelfReads>;

/** The four writes, each settling the reads it moves. */
function useShelfWrites() {
  const queryClient = useQueryClient();
  // Every write moves what some unset key falls back to, and the keys listed;
  // so does losing to another write, whose terms this screen has not read.
  const settle = () => {
    dropShelfTerms(queryClient);
    void queryClient.invalidateQueries({
      queryKey: getGetCirculationQueryKey(),
    });
  };
  const options = {
    mutation: {
      onSuccess: settle,
      onError: (error: unknown) => {
        if (changedMeanwhile(error)) settle();
      },
    },
  };
  return {
    putCollection: usePutCollectionTerms(options),
    clearCollection: useDeleteCollectionTerms(options),
    putCell: usePutCellTerms(options),
    clearCell: useDeleteCellTerms(options),
  };
}

type ShelfWrites = ReturnType<typeof useShelfWrites>;

/** What one key reads, once `GET /circulation` has answered. */
function answerFrom(
  reads: ShelfReads,
  key: ShelfKey,
): ShelfTermsOut | undefined {
  if (reads.circulation.data === undefined) return undefined;
  const column = reads.current.findIndex((each) => each.id === key.categoryId);
  return shelfAnswer(
    key,
    reads.circulation.data,
    reads.categoryTerms[column]?.data,
  );
}

function saveShelfTerms(
  writes: ShelfWrites,
  { collectionId, categoryId }: ShelfKey,
  data: ShelfTermsIn,
  callbacks: TermsCallbacks,
): void {
  if (categoryId === null) {
    writes.putCollection.mutate({ collectionId, data }, callbacks);
  } else {
    writes.putCell.mutate({ categoryId, collectionId, data }, callbacks);
  }
}

function clearShelfTerms(
  writes: ShelfWrites,
  { collectionId, categoryId }: ShelfKey,
  callbacks: TermsCallbacks,
): void {
  if (categoryId === null) {
    writes.clearCollection.mutate({ collectionId }, callbacks);
  } else {
    writes.clearCell.mutate({ categoryId, collectionId }, callbacks);
  }
}

/** The first read that failed, in the order the grid needs them. */
function firstShelfError(reads: ShelfReads): unknown {
  return (
    reads.collections.error ??
    reads.categories.error ??
    reads.circulation.error ??
    reads.categoryTerms.find((query) => query.error)?.error ??
    null
  );
}

export interface UseShelfKeyResult {
  answer: ShelfTermsOut | undefined;
  /** The GET's failure: the collection gone or withheld since the list was read. */
  error: unknown;
}

/**
 * One key's terms as the server answers them: its own, or its fallback and the
 * key that came from. Asked when an editor opens, so an opt in is prefilled
 * from the fallback the server answered rather than one worked out here.
 */
export function useShelfKey({
  collectionId,
  categoryId,
}: ShelfKey): UseShelfKeyResult {
  const options = { query: { retry: false } };
  const query = useQuery(
    categoryId === null
      ? getGetCollectionTermsQueryOptions(collectionId, options)
      : getGetCellTermsQueryOptions(categoryId, collectionId, options),
  );
  return { answer: query.data, error: query.error };
}

export interface UseOpenAthensSettingsResult {
  /** Undefined while it loads, outside library mode, and on a refusal, which `error` then carries. */
  settings: OpenAthensSettingsOut | undefined;
  save: (data: OpenAthensSettingsIn) => void;
  isSaving: boolean;
  /** The read's error, else the last save's. */
  error: unknown;
}

/**
 * The library's OpenAthens connector, read and written. Experimental.
 *
 * **Asked only in library mode**, for `useLcpSettings`'s reason. A save
 * answers with the settings as stored, which replace the query's copy.
 */
export function useOpenAthensSettings(
  libraryMode: boolean,
): UseOpenAthensSettingsResult {
  const queryClient = useQueryClient();
  const query = useGetOpenathensSettings({
    query: { enabled: libraryMode, retry: false },
  });
  const saving = useSetOpenathensSettings({
    mutation: {
      onSuccess: (stored: OpenAthensSettingsOut) =>
        queryClient.setQueryData(getGetOpenathensSettingsQueryKey(), stored),
    },
  });

  return {
    settings: libraryMode ? query.data : undefined,
    save: (data) => saving.mutate({ data }),
    isSaving: saving.isPending,
    error: (libraryMode ? query.error : null) ?? saving.error ?? null,
  };
}

/** Rows per page of the staff action log. */
export const STAFF_LOG_PAGE_SIZE = 50;

export interface UseStaffLogResult {
  /** The page shown, newest first; empty until the first answer. */
  entries: StaffActionOut[];
  page: number;
  /** Whether an older page exists. */
  hasOlder: boolean;
  showPage: (page: number) => void;
  error: unknown;
}

/**
 * The staff action log, a page at a time, newest first (ticket 890).
 *
 * **Asked only in library mode**, for `useLcpSettings`'s reason: it logs
 * patrons and desk due dates, which a household has none of. The page shown
 * stays up while the next loads, so the buttons do not jump.
 */
export function useStaffLog(libraryMode: boolean): UseStaffLogResult {
  const [page, setPage] = useState(1);
  const query = useStaffActions(
    { page, page_size: STAFF_LOG_PAGE_SIZE },
    {
      query: {
        enabled: libraryMode,
        retry: false,
        placeholderData: keepPreviousData,
      },
    },
  );
  const total = query.data?.total ?? 0;
  return {
    entries: query.data?.items ?? [],
    page,
    hasOlder: page * STAFF_LOG_PAGE_SIZE < total,
    showPage: setPage,
    error: query.error,
  };
}
