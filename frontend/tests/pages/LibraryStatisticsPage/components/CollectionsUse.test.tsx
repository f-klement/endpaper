/** Tests for src/pages/LibraryStatisticsPage/components/CollectionsUse.tsx: each collection's use. */

import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import {
  StatisticsPeriod,
  StatisticsComparison,
  type StatisticsCollectionOut,
  type StatisticsCollectionsOut,
} from "../../../../src/api/generated/model";
import CollectionsUse from "../../../../src/pages/LibraryStatisticsPage/components/CollectionsUse";
import type { PeriodChoice } from "../../../../src/pages/LibraryStatisticsPage/types";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const COLLECTIONS = "/api/statistics/collections";

const MONTH: PeriodChoice = {
  period: StatisticsPeriod.month,
  on: null,
  start: "",
  last: "",
  comparison: StatisticsComparison.previous,
};

let api: MockApi;

function row(
  name: string | null,
  copies: number,
  issues: number,
  idle: number,
): StatisticsCollectionOut {
  return {
    collection_id: name === null ? null : copies,
    name,
    copies,
    issues,
    idle,
  };
}

function table(
  collections: StatisticsCollectionOut[],
  complete = true,
): StatisticsCollectionsOut {
  return {
    period: { start: "2026-11-01", last: "2026-11-30" },
    complete,
    idle_months: 24,
    collections,
  };
}

beforeEach(() => {
  api = mockApi();
  api.on(COLLECTIONS, {
    body: table([row("Fiction", 30, 30, 3), row(null, 10, 0, 10)]),
  });
});

/** The cells of the row whose first cell reads `name`. */
async function cellsOf(name: string): Promise<string[]> {
  const first = await screen.findByRole("cell", { name });
  return [...first.closest("tr")!.querySelectorAll("td")].map(
    (cell) => cell.textContent ?? "",
  );
}

describe("CollectionsUse", () => {
  it("gives a collection its turnover, relative use and idle share", async () => {
    renderWithProviders(<CollectionsUse choice={MONTH} />);
    // 30 of 30 loans on 30 of 40 copies: turnover 1, relative use 1 / 0.75.
    expect(await cellsOf("Fiction")).toEqual([
      "Fiction",
      "30",
      "30",
      "1.00",
      "1.33",
      "10%",
    ]);
  });

  it("names the copies filed in no collection", async () => {
    renderWithProviders(<CollectionsUse choice={MONTH} />);
    expect(await cellsOf("Filed in no collection")).toEqual([
      "Filed in no collection",
      "10",
      "0",
      "0.00",
      "0.00",
      "100%",
    ]);
  });

  it("heads the idle column with the horizon the server read", async () => {
    renderWithProviders(<CollectionsUse choice={MONTH} />);
    expect(
      await screen.findByRole("columnheader", {
        name: "Not lent in 24 months",
      }),
    ).toBeInTheDocument();
  });

  it("says no copy is held when only the empty filed nowhere row came", async () => {
    api.on(COLLECTIONS, { body: table([row(null, 0, 0, 0)]) });
    renderWithProviders(<CollectionsUse choice={MONTH} />);
    expect(await screen.findByText("No copy is held.")).toBeInTheDocument();
  });

  it("marks a table that may count short", async () => {
    api.on(COLLECTIONS, { body: table([row("Fiction", 1, 1, 0)], false) });
    renderWithProviders(<CollectionsUse choice={MONTH} />);
    await screen.findByText("Fiction");
    expect(screen.getByText(/^May be short/)).toBeInTheDocument();
  });

  it("asks for the chosen period", async () => {
    renderWithProviders(<CollectionsUse choice={MONTH} />);
    await screen.findByText("Fiction");
    expect(api.lastCall(COLLECTIONS)?.url).toContain("period=month");
  });
});
