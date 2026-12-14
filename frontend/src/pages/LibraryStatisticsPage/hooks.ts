/**
 * Data for the library statistics page: the whole of its contact with the API.
 */

import { keepPreviousData, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { saveText } from "../../api/mutator";
import {
  getReadCounterQueryKey,
  getReadOverviewQueryKey,
  getReadTabQueryKey,
  getReadVisitsQueryKey,
  issueCounter,
  useEnterDayVisits,
  useEnterMonthVisits,
  useImportVisits,
  useReadBusyTimes,
  useReadCollections,
  useReadCounter,
  useReadDeviceUptime,
  useReadFileSaturation,
  useReadMostLent,
  useReadOverview,
  useReadQueues,
  useReadStocktakes,
  useReadSystem,
  useReadTab,
  useReadVisits,
  useReadWeeding,
  useRemoveDayVisits,
  useRemoveMonthVisits,
  useRevokeCounter,
} from "../../api/generated/endpoints/statistics/statistics";
import {
  StatisticsPeriod,
  StatisticsTab,
  type ReadOverviewParams,
  type ReadStocktakesParams,
  type StatisticsBusyTimesOut,
  type StatisticsCollectionsOut,
  type StatisticsCounterOut,
  type StatisticsMostLentOut,
  type StatisticsOverviewOut,
  type StatisticsQueuesOut,
  type StatisticsSaturationOut,
  type StatisticsStocktakesOut,
  type StatisticsSystemOut,
  type StatisticsUptimeOut,
  type StatisticsVisitsImportOut,
  type StatisticsVisitsYearOut,
  type StatisticsWeedingOut,
} from "../../api/generated/model";
import { OVERVIEW, type PeriodChoice, type StatisticsView } from "./types";

export interface UseFiguresResult {
  /** The open view's answer: its period, its comparison and its tiles. */
  overview: StatisticsOverviewOut | undefined;
  /** The tabs this reader may open, in the page's order; empty until the overview answers. */
  tabs: StatisticsTab[];
  /** False for a custom period with a day still empty: nothing is asked. */
  isAsked: boolean;
  isLoading: boolean;
  error: unknown;
  refetch: () => void;
}

/**
 * The period a choice names, as a query.
 *
 * A custom period sends its two days and no `on`; a calendar period sends
 * `on` alone, or nothing for today, so a custom range typed earlier cannot
 * ride along with it.
 */
export function spanParams(choice: PeriodChoice): ReadStocktakesParams {
  if (choice.period === StatisticsPeriod.custom) {
    return { period: choice.period, start: choice.start, last: choice.last };
  }
  // `on` is left out rather than sent null: the generated client writes a null
  // as the string "null", which the server refuses as a date.
  const on = choice.on === null ? {} : { on: choice.on };
  return { period: choice.period, ...on };
}

/** The query a choice makes for tiles: its period and its comparison. */
export function overviewParams(choice: PeriodChoice): ReadOverviewParams {
  return { ...spanParams(choice), comparison: choice.comparison };
}

/** Whether a choice names a whole period: a custom one needs both days. */
export function isComplete(choice: PeriodChoice): boolean {
  return (
    choice.period !== StatisticsPeriod.custom ||
    (choice.start !== "" && choice.last !== "")
  );
}

/**
 * The last answer of the same tab, kept up while the next loads.
 *
 * One observer reads every tab, so `keepPreviousData` alone would draw the
 * catalogue's tiles under the stocktake tab until its answer came.
 */
function keptWithin(view: StatisticsView) {
  const path = view === OVERVIEW ? null : getReadTabQueryKey(view)[0];
  return (
    previous: StatisticsOverviewOut | undefined,
    query: { queryKey: readonly unknown[] } | undefined,
  ) => (query?.queryKey[0] === path ? previous : undefined);
}

/**
 * The tiles of one view over the chosen period: the overview's, or one tab's.
 *
 * **The overview is always asked**, whichever view is open, because its
 * answer names the tabs this reader may open; a tab's own query runs only
 * while that tab is open.
 */
export function useFigures(
  choice: PeriodChoice,
  view: StatisticsView,
): UseFiguresResult {
  const isAsked = isComplete(choice);
  const params = overviewParams(choice);
  // The last answer stays up while the next loads, so the period bar keeps
  // its span and stepping twice in a row does not lose the step buttons.
  const overview = useReadOverview(params, {
    query: { enabled: isAsked, placeholderData: keepPreviousData },
  });
  const isTab = view !== OVERVIEW;
  const tab = useReadTab(isTab ? view : StatisticsTab.collection, params, {
    query: { enabled: isAsked && isTab, placeholderData: keptWithin(view) },
  });
  const shown = isTab ? tab : overview;
  return {
    overview: shown.data,
    tabs: overview.data?.tabs ?? [],
    isAsked,
    isLoading: isAsked && shown.isPending,
    error: shown.error,
    refetch: () => void shown.refetch(),
  };
}

export interface UseStocktakesResult {
  stocktakes: StatisticsStocktakesOut | undefined;
  /** False for a custom period with a day still empty: nothing is asked. */
  isAsked: boolean;
  isLoading: boolean;
  error: unknown;
}

/**
 * The stocktake tab's table and list over the chosen period. Only that tab
 * mounts a reader of it, so nothing is asked while another view is open.
 */
export function useStocktakes(choice: PeriodChoice): UseStocktakesResult {
  const isAsked = isComplete(choice);
  const query = useReadStocktakes(spanParams(choice), {
    query: { enabled: isAsked, placeholderData: keepPreviousData },
  });
  return {
    stocktakes: query.data,
    isAsked,
    isLoading: isAsked && query.isPending,
    error: query.error,
  };
}

/** A table read over the chosen period, or over a horizon of months. */
export interface UseTableResult<T> {
  table: T | undefined;
  /** False for a custom period with a day still empty: nothing is asked. */
  isAsked: boolean;
  isLoading: boolean;
  error: unknown;
}

/**
 * The circulation tab's most lent copies over the chosen period. Only that
 * tab mounts a reader of it.
 */
export function useMostLent(
  choice: PeriodChoice,
): UseTableResult<StatisticsMostLentOut> {
  const isAsked = isComplete(choice);
  const query = useReadMostLent(spanParams(choice), {
    query: { enabled: isAsked, placeholderData: keepPreviousData },
  });
  return {
    table: query.data,
    isAsked,
    isLoading: isAsked && query.isPending,
    error: query.error,
  };
}

/**
 * The digital tab's files with a limit over the chosen period, the most days
 * full first (DIG3). Only that tab mounts a reader of it.
 */
export function useFileSaturation(
  choice: PeriodChoice,
): UseTableResult<StatisticsSaturationOut> {
  const isAsked = isComplete(choice);
  const query = useReadFileSaturation(spanParams(choice), {
    query: { enabled: isAsked, placeholderData: keepPreviousData },
  });
  return {
    table: query.data,
    isAsked,
    isLoading: isAsked && query.isPending,
    error: query.error,
  };
}

/**
 * The devices tab's strip: each joined device's share online per day over the
 * whole months of the chosen period (DEV2). Its route refuses all but an
 * admin, so only an admin's page mounts a reader of it.
 */
export function useDeviceUptime(
  choice: PeriodChoice,
): UseTableResult<StatisticsUptimeOut> {
  const isAsked = isComplete(choice);
  const query = useReadDeviceUptime(spanParams(choice), {
    query: { enabled: isAsked, placeholderData: keepPreviousData },
  });
  return {
    table: query.data,
    isAsked,
    isLoading: isAsked && query.isPending,
    error: query.error,
  };
}

/**
 * The collection tab's use of each collection over the chosen period. Which
 * collections arrive is the server's decision: one the reader may not be
 * told of has no row.
 */
export function useCollectionsUse(
  choice: PeriodChoice,
): UseTableResult<StatisticsCollectionsOut> {
  const isAsked = isComplete(choice);
  const query = useReadCollections(spanParams(choice), {
    query: { enabled: isAsked, placeholderData: keepPreviousData },
  });
  return {
    table: query.data,
    isAsked,
    isLoading: isAsked && query.isPending,
    error: query.error,
  };
}

/**
 * The weeding list: copies held not lent in `months` months. It reads no
 * period, so the period bar leaves it alone.
 */
export function useWeeding(
  months: number,
): UseTableResult<StatisticsWeedingOut> {
  const query = useReadWeeding(
    { months },
    { query: { placeholderData: keepPreviousData } },
  );
  return {
    table: query.data,
    isAsked: true,
    isLoading: query.isPending,
    error: query.error,
  };
}

/**
 * The requests tab's queue table: the titles somebody waits for now, the
 * longest queue first. It reads no period, so the period bar leaves it alone.
 */
export function useQueues(): UseTableResult<StatisticsQueuesOut> {
  const query = useReadQueues();
  return {
    table: query.data,
    isAsked: true,
    isLoading: query.isPending,
    error: query.error,
  };
}

/**
 * The system tab's facts that are no count: the schema head, the last archive
 * and the last restore. Only that tab mounts a reader of it, and only an admin
 * is offered that tab.
 *
 * **Never stale once opened** (`staleTime: 0`): a backup downloaded or restored
 * from the settings invalidates nothing here, so the default half minute would
 * show the record from before it.
 */
export function useSystemFacts(): UseTableResult<StatisticsSystemOut> {
  const query = useReadSystem({ query: { staleTime: 0 } });
  return {
    table: query.data,
    isAsked: true,
    isLoading: query.isPending,
    error: query.error,
  };
}

/**
 * The hours tab's busy times over the chosen period: the desk's work by
 * weekday and hour, and the usual week's opening hours to draw it over. What
 * the cells count for this reader is the server's decision.
 */
export function useBusyTimes(
  choice: PeriodChoice,
): UseTableResult<StatisticsBusyTimesOut> {
  const isAsked = isComplete(choice);
  const query = useReadBusyTimes(spanParams(choice), {
    query: { enabled: isAsked, placeholderData: keepPreviousData },
  });
  return {
    table: query.data,
    isAsked,
    isLoading: isAsked && query.isPending,
    error: query.error,
  };
}

export interface UseVisitsResult {
  /** What was entered for the year: each month, and each day counted. */
  year: StatisticsVisitsYearOut | undefined;
  isLoading: boolean;
  error: unknown;
  enterDay: (day: string, visits: number) => void;
  removeDay: (day: string) => void;
  enterMonth: (month: number, visits: number) => void;
  removeMonth: (month: number) => void;
  importFile: (file: File) => void;
  /** What the last file set, until another write. */
  imported: StatisticsVisitsImportOut | undefined;
  /** The last write's refusal, until another write. */
  refused: unknown;
  isSaving: boolean;
}

/**
 * The visits an admin typed in or imported for one year, and the writes that
 * change them. Each write answers its year, which replaces the one shown, and
 * marks the tiles stale, since the visits figure reads what was written.
 */
export function useVisits(year: number): UseVisitsResult {
  const queryClient = useQueryClient();
  const query = useReadVisits({ year });
  const answered = (data: StatisticsVisitsYearOut) => {
    queryClient.setQueryData(getReadVisitsQueryKey({ year: data.year }), data);
    void invalidateTiles();
  };
  const invalidateTiles = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: getReadOverviewQueryKey() }),
      queryClient.invalidateQueries({
        queryKey: [getReadTabQueryKey(StatisticsTab.hours)[0]],
      }),
    ]);
  const onYear = { mutation: { onSuccess: answered } };
  const enterDay = useEnterDayVisits(onYear);
  const removeDay = useRemoveDayVisits(onYear);
  const enterMonth = useEnterMonthVisits(onYear);
  const removeMonth = useRemoveMonthVisits(onYear);
  const importFile = useImportVisits({
    mutation: {
      onSuccess: () => {
        void queryClient.invalidateQueries({
          queryKey: getReadVisitsQueryKey({ year }),
        });
        void invalidateTiles();
      },
    },
  });
  const writes = [enterDay, removeDay, enterMonth, removeMonth, importFile];
  const last = writes.find((write) => write.isError);
  return {
    year: query.data,
    isLoading: query.isPending,
    error: query.error,
    enterDay: (day, visits) => {
      reset(writes);
      enterDay.mutate({ day, data: { visits } });
    },
    removeDay: (day) => {
      reset(writes);
      removeDay.mutate({ day });
    },
    enterMonth: (month, visits) => {
      reset(writes);
      enterMonth.mutate({ year, month, data: { visits } });
    },
    removeMonth: (month) => {
      reset(writes);
      removeMonth.mutate({ year, month });
    },
    importFile: (file) => {
      reset(writes);
      importFile.mutate({ data: { file } });
    },
    imported: importFile.data,
    refused: last?.error ?? null,
    isSaving: writes.some((write) => write.isPending),
  };
}

/** Clears every write's last answer, so only the newest is shown. */
function reset(writes: { reset: () => void }[]): void {
  for (const write of writes) write.reset();
}

/** Hand a table written as CSV (`lib/csv.ts`) to the browser as a download. */
export function saveCsv(text: string, filename: string): void {
  saveText(text, filename, "text/csv;charset=utf-8");
}

export interface UseDoorCounterResult {
  /** Whether a token is in force, and when it was issued and ends. Never the token. */
  counter: StatisticsCounterOut | undefined;
  isLoading: boolean;
  error: unknown;
  /** The token just issued, held in this hook's state alone. */
  token: string | null;
  /** Where the counter posts its file, with the token as a bearer token. */
  address: string;
  issue: () => void;
  revoke: () => void;
  isSaving: boolean;
  /** The last write's refusal, until another write. */
  refused: unknown;
}

/**
 * The door counter's token (owner Q289), an admin's to issue, reissue and end.
 *
 * **The token lives in this hook's React state and nowhere else**: the server
 * keeps only its digest and never answers it again. So the issue is a plain
 * call rather than a mutation hook, whose answer would sit in the mutation
 * cache after the panel closed; it never reaches a query key or storage
 * either. Unmounting the panel drops it for good. Only the token's dates go
 * into the query cache, under the read's own key.
 */
export function useDoorCounter(): UseDoorCounterResult {
  const queryClient = useQueryClient();
  const query = useReadCounter();
  const [token, setToken] = useState<string | null>(null);
  const [issuing, setIssuing] = useState(false);
  const [issueRefused, setIssueRefused] = useState<unknown>(null);
  const answered = (counter: StatisticsCounterOut) =>
    queryClient.setQueryData(getReadCounterQueryKey(), counter);
  const revoke = useRevokeCounter({
    mutation: {
      onSuccess: (counter) => {
        setToken(null);
        answered(counter);
      },
    },
  });
  const issue = () => {
    setIssueRefused(null);
    revoke.reset();
    setIssuing(true);
    void issueCounter()
      .then(
        (issued) => {
          setToken(issued.token);
          answered(issued.counter);
        },
        (cause: unknown) => setIssueRefused(cause),
      )
      .finally(() => setIssuing(false));
  };
  return {
    counter: query.data,
    isLoading: query.isPending,
    error: query.error,
    token,
    address: `${window.location.origin}/api/statistics/visits/import`,
    issue,
    revoke: () => {
      setIssueRefused(null);
      revoke.mutate();
    },
    isSaving: issuing || revoke.isPending,
    refused: issueRefused ?? revoke.error,
  };
}
