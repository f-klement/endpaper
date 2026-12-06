/** Tests for src/pages/LibraryStatisticsPage/components/BusyTimes.tsx: the heatmap over the opening hours. */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import {
  Locale,
  StatisticsComparison,
  StatisticsPeriod,
  type StatisticsBusyTimesOut,
} from "../../../../src/api/generated/model";
import BusyTimes, {
  isOpenAt,
} from "../../../../src/pages/LibraryStatisticsPage/components/BusyTimes";
import type { PeriodChoice } from "../../../../src/pages/LibraryStatisticsPage/types";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const BUSY = "/api/statistics/busy-times";

const MONTH: PeriodChoice = {
  period: StatisticsPeriod.month,
  on: null,
  start: "",
  last: "",
  comparison: StatisticsComparison.none,
};

const MORNING = [{ opens: "09:00", closes: "12:30" }];

let api: MockApi;

function busy(
  rest: Partial<StatisticsBusyTimesOut> = {},
): StatisticsBusyTimesOut {
  return {
    period: { start: "2026-11-01", last: "2026-11-30" },
    complete: true,
    cells: [{ weekday: 1, hour: 10, value: 1200 }],
    week: [MORNING, [], [], [], [], [], []],
    ...rest,
  };
}

/** The cell of one weekday's row, by its hour. */
function cell(weekday: string, hour: number): HTMLElement {
  const row = screen.getByRole("rowheader", { name: weekday }).closest("tr");
  const found = within(row as HTMLElement).getAllByRole("cell")[hour];
  if (found === undefined) throw new Error(`No cell at hour ${hour}`);
  return found;
}

beforeEach(() => {
  api = mockApi();
  api.on(BUSY, { body: busy() });
});

describe("isOpenAt", () => {
  it("counts an hour the library opens inside", () => {
    expect(isOpenAt([{ opens: "09:30", closes: "10:00" }], 9)).toBe(true);
  });

  it("counts an hour the library closes inside", () => {
    expect(isOpenAt(MORNING, 12)).toBe(true);
  });

  it("does not count the hour a span closes at", () => {
    expect(isOpenAt([{ opens: "09:00", closes: "12:00" }], 12)).toBe(false);
  });

  it("does not count a day with no span", () => {
    expect(isOpenAt([], 10)).toBe(false);
  });
});

describe("BusyTimes", () => {
  it("writes each cell's count for a screen reader", async () => {
    renderWithProviders(<BusyTimes choice={MONTH} />);
    await screen.findByText("Busy times at the desk", { selector: "h2" });
    expect(cell("Mon", 10)).toHaveTextContent("1,200");
    expect(cell("Tue", 10)).toHaveTextContent("0");
  });

  it("outlines the hours the usual week is open", async () => {
    renderWithProviders(<BusyTimes choice={MONTH} />);
    await screen.findByText("Busy times at the desk", { selector: "h2" });
    const open = [8, 9, 12, 13].map((hour) => cell("Mon", hour).dataset.open);
    expect(open).toEqual([undefined, "true", "true", undefined]);
  });

  it("shows the numbers when asked", async () => {
    const user = userEvent.setup();
    renderWithProviders(<BusyTimes choice={MONTH} />);
    await user.click(
      await screen.findByRole("button", { name: "Show the numbers" }),
    );
    const figure = within(cell("Mon", 10)).getByText("1,200");
    expect(figure).not.toHaveClass("sr-only");
  });

  it("says a period cutting a month may be short", async () => {
    api.on(BUSY, { body: busy({ complete: false }) });
    renderWithProviders(<BusyTimes choice={MONTH} />);
    expect(
      await screen.findByText(/^Only the whole months inside the period/),
    ).toBeInTheDocument();
  });

  it("says so when nothing was counted", async () => {
    api.on(BUSY, { body: busy({ cells: [] }) });
    renderWithProviders(<BusyTimes choice={MONTH} />);
    expect(
      await screen.findByText(/^Nothing was counted at the desk/),
    ).toBeInTheDocument();
  });

  it("names the weekdays and the heading in German", async () => {
    renderWithProviders(<BusyTimes choice={MONTH} />, { locale: Locale.de });
    await screen.findByText("Betrieb an der Theke", { selector: "h2" });
    expect(cell("Mo", 10)).toHaveTextContent("1.200");
  });
});
