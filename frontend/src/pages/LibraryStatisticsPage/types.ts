import type {
  StatisticsComparison,
  StatisticsPeriod,
  StatisticsTab,
} from "../../api/generated/model";

/** The view that is not a tab of the server's: the overview's tiles. */
export const OVERVIEW = "overview";

/** What the page shows: the overview, or one tab the server offered. */
export type StatisticsView = typeof OVERVIEW | StatisticsTab;

/**
 * What the period bar has chosen.
 *
 * `on` is a day inside a calendar period, null for today in the library's
 * zone, which the server decides. `start` and `last` are read only for a
 * custom period, as ISO dates, empty until the reader fills them.
 */
export interface PeriodChoice {
  period: StatisticsPeriod;
  on: string | null;
  start: string;
  last: string;
  comparison: StatisticsComparison;
}
