/** Tests for src/pages/LibraryStatisticsPage/hooks.ts: the query a choice makes. */

import { describe, expect, it } from "vitest";

import {
  StatisticsComparison,
  StatisticsPeriod,
} from "../../../src/api/generated/model";
import {
  isComplete,
  overviewParams,
  spanParams,
} from "../../../src/pages/LibraryStatisticsPage/hooks";
import type { PeriodChoice } from "../../../src/pages/LibraryStatisticsPage/types";

const MONTH: PeriodChoice = {
  period: StatisticsPeriod.month,
  on: null,
  start: "2026-01-01",
  last: "2026-01-31",
  comparison: StatisticsComparison.previous,
};

describe("overviewParams", () => {
  it("sends no day for today, since a null would reach the server as the word null", () => {
    expect(overviewParams(MONTH)).toEqual({
      period: StatisticsPeriod.month,
      comparison: StatisticsComparison.previous,
    });
  });

  it("sends the chosen day of a calendar period and not the custom days", () => {
    expect(overviewParams({ ...MONTH, on: "2026-10-15" })).toEqual({
      period: StatisticsPeriod.month,
      on: "2026-10-15",
      comparison: StatisticsComparison.previous,
    });
  });

  it("sends a custom period's two days and no single day", () => {
    const custom = {
      ...MONTH,
      period: StatisticsPeriod.custom,
      on: "2026-10-15",
    };
    expect(overviewParams(custom)).toEqual({
      period: StatisticsPeriod.custom,
      start: "2026-01-01",
      last: "2026-01-31",
      comparison: StatisticsComparison.previous,
    });
  });
});

describe("spanParams", () => {
  it("sends no comparison, which the stocktake table does not take", () => {
    expect(spanParams({ ...MONTH, on: "2026-10-15" })).toEqual({
      period: StatisticsPeriod.month,
      on: "2026-10-15",
    });
  });
});

describe("isComplete", () => {
  it("holds a calendar period complete with no days typed", () => {
    expect(isComplete({ ...MONTH, start: "", last: "" })).toBe(true);
  });

  it("holds a custom period incomplete until its last day is in", () => {
    const custom = { ...MONTH, period: StatisticsPeriod.custom, last: "" };
    expect(isComplete(custom)).toBe(false);
  });
});
