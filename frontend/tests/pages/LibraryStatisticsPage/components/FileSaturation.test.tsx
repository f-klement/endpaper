/** Tests for src/pages/LibraryStatisticsPage/components/FileSaturation.tsx: the files with every place taken. */

import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import {
  StatisticsComparison,
  StatisticsPeriod,
  type StatisticsSaturationOut,
} from "../../../../src/api/generated/model";
import FileSaturation from "../../../../src/pages/LibraryStatisticsPage/components/FileSaturation";
import type { PeriodChoice } from "../../../../src/pages/LibraryStatisticsPage/types";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const SATURATION = "/api/statistics/file-saturation";

const MONTH: PeriodChoice = {
  period: StatisticsPeriod.month,
  on: null,
  start: "",
  last: "",
  comparison: StatisticsComparison.none,
};

let api: MockApi;

function saturation(
  files: StatisticsSaturationOut["files"],
  total = files.length,
): StatisticsSaturationOut {
  return {
    period: { start: "2026-11-01", last: "2026-11-30" },
    complete: true,
    days: 30,
    total,
    files,
  };
}

beforeEach(() => {
  api = mockApi();
  api.on(SATURATION, {
    body: saturation([
      { book_id: 1, title: "Wanted", copies: 2, full_days: 15 },
      { book_id: 2, title: "Spare", copies: 1, full_days: 0 },
    ]),
  });
});

describe("FileSaturation", () => {
  it("lists each file with its places, its days full and their share of the period", async () => {
    renderWithProviders(<FileSaturation choice={MONTH} />);
    const rows = await screen.findAllByRole("row");
    expect(rows.slice(1).map((entry) => entry.textContent)).toEqual([
      "Wanted21550%",
      "Spare100%",
    ]);
  });

  it("asks for the chosen period", async () => {
    renderWithProviders(<FileSaturation choice={MONTH} />);
    await screen.findByText("Wanted");
    expect(api.lastCall(SATURATION)?.url).toContain("period=month");
  });

  it("says how many files are left out past the rows sent", async () => {
    api.on(SATURATION, {
      body: saturation(
        [{ book_id: 1, title: "Wanted", copies: 1, full_days: 1 }],
        140,
      ),
    });
    renderWithProviders(<FileSaturation choice={MONTH} />);
    expect(
      await screen.findByText("The 1 fullest of 140 files."),
    ).toBeInTheDocument();
  });

  it("says so in German when no file lends a limited number", async () => {
    api.on(SATURATION, { body: saturation([]) });
    renderWithProviders(<FileSaturation choice={MONTH} />, { locale: "de" });
    expect(
      await screen.findByText(
        "Keine Datei verleiht eine begrenzte Zahl zugleich.",
      ),
    ).toBeInTheDocument();
  });

  it("says a period with nothing whole to count was not counted, rather than that no file is limited", async () => {
    api.on(SATURATION, {
      body: { ...saturation([]), complete: false, days: 0 },
    });
    renderWithProviders(<FileSaturation choice={MONTH} />);
    await screen.findByText(
      "Nothing to show for this period: members see whole months only, and loans older than the retention period are no longer kept.",
    );
    expect(
      screen.queryByText("No file lends a limited number at once."),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/^May be short/)).not.toBeInTheDocument();
  });
});
