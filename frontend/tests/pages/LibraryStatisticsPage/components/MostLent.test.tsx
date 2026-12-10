/** Tests for src/pages/LibraryStatisticsPage/components/MostLent.tsx: the copies lent most. */

import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import {
  StatisticsComparison,
  StatisticsPeriod,
  type StatisticsMostLentOut,
} from "../../../../src/api/generated/model";
import MostLent from "../../../../src/pages/LibraryStatisticsPage/components/MostLent";
import type { PeriodChoice } from "../../../../src/pages/LibraryStatisticsPage/types";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const MOST_LENT = "/api/statistics/most-lent";

const YEAR: PeriodChoice = {
  period: StatisticsPeriod.year,
  on: null,
  start: "",
  last: "",
  comparison: StatisticsComparison.none,
};

let api: MockApi;

function lent(copies: StatisticsMostLentOut["copies"]): StatisticsMostLentOut {
  return {
    period: { start: "2026-01-01", last: "2026-12-31" },
    complete: true,
    copies,
  };
}

beforeEach(() => {
  api = mockApi();
  api.on(MOST_LENT, {
    body: lent([
      { book_id: 1, title: "Popular", loans: 1200 },
      { book_id: 2, title: "Quiet", loans: 2 },
    ]),
  });
});

describe("MostLent", () => {
  it("lists the copies in the order the server sent, with their loans", async () => {
    renderWithProviders(<MostLent choice={YEAR} />);
    const rows = await screen.findAllByRole("row");
    expect(rows.slice(1).map((entry) => entry.textContent)).toEqual([
      "Popular1,200",
      "Quiet2",
    ]);
  });

  it("asks for the chosen period", async () => {
    renderWithProviders(<MostLent choice={YEAR} />);
    await screen.findByText("Popular");
    expect(api.lastCall(MOST_LENT)?.url).toContain("period=year");
  });

  it("says so when nothing was lent", async () => {
    api.on(MOST_LENT, { body: lent([]) });
    renderWithProviders(<MostLent choice={YEAR} />);
    expect(
      await screen.findByText("Nothing was lent in the period."),
    ).toBeInTheDocument();
  });

  it("says a period with nothing whole to count was not counted, rather than that nothing was lent", async () => {
    api.on(MOST_LENT, { body: { ...lent([]), complete: false } });
    renderWithProviders(<MostLent choice={YEAR} />);
    await screen.findByText(
      "Nothing to show for this period: members see whole months only, and loans older than the retention period are no longer kept.",
    );
    expect(
      screen.queryByText("Nothing was lent in the period."),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/^May be short/)).not.toBeInTheDocument();
  });
});
