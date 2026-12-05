/**
 * Data for the library statistics page: the whole of its contact with the API.
 */

import { keepPreviousData } from "@tanstack/react-query";

import { saveText } from "../../api/mutator";
import {
  getReadTabQueryKey,
  useReadCollections,
  useReadMostLent,
  useReadOverview,
  useReadStocktakes,
  useReadTab,
  useReadWeeding,
} from "../../api/generated/endpoints/statistics/statistics";
import {
  StatisticsPeriod,
  StatisticsTab,
  type ReadOverviewParams,
  type ReadStocktakesParams,
  type StatisticsCollectionsOut,
  type StatisticsMostLentOut,
  type StatisticsOverviewOut,
  type StatisticsStocktakesOut,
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

/** Hand a table written as CSV (`lib/csv.ts`) to the browser as a download. */
export function saveCsv(text: string, filename: string): void {
  saveText(text, filename, "text/csv;charset=utf-8");
}
