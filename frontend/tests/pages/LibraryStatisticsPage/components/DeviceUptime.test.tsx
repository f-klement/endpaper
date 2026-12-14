/** Tests for src/pages/LibraryStatisticsPage/components/DeviceUptime.tsx: each Lectern's share online by day. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  StatisticsComparison,
  StatisticsPeriod,
  type StatisticsUptimeOut,
} from "../../../../src/api/generated/model";
import DeviceUptime from "../../../../src/pages/LibraryStatisticsPage/components/DeviceUptime";
import type { PeriodChoice } from "../../../../src/pages/LibraryStatisticsPage/types";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const UPTIME = "/api/statistics/device-uptime";

const MONTH: PeriodChoice = {
  period: StatisticsPeriod.month,
  on: null,
  start: "",
  last: "",
  comparison: StatisticsComparison.none,
};

let api: MockApi;

function uptime(rest: Partial<StatisticsUptimeOut> = {}): StatisticsUptimeOut {
  return {
    period: { start: "2026-10-01", last: "2026-11-30" },
    complete: true,
    first: "2026-10-30",
    devices: [
      { station_id: 1, label: "Front hall", shares: [100, 50, 0] },
      { station_id: 2, label: "Lectern 2", shares: [25, 0, 75] },
    ],
    ...rest,
  };
}

beforeEach(() => {
  api = mockApi();
  api.on(UPTIME, { body: uptime() });
});

describe("DeviceUptime", () => {
  it("heads each day by its day of the month, across the turn of a month", async () => {
    renderWithProviders(<DeviceUptime choice={MONTH} />);
    const [header] = await screen.findAllByRole("columnheader", {
      name: "Lectern",
    });
    const cells = header?.closest("tr")?.querySelectorAll("th") ?? [];
    expect([...cells].slice(1).map((cell) => cell.textContent)).toEqual([
      "30",
      "31",
      "1",
    ]);
  });

  it("gives each Lectern a row of its shares by day, for a screen reader", async () => {
    renderWithProviders(<DeviceUptime choice={MONTH} />);
    const rows = await screen.findAllByRole("row");
    expect(rows.slice(1).map((entry) => entry.textContent)).toEqual([
      "Front hall100%50%0%",
      "Lectern 225%0%75%",
    ]);
  });

  it("draws two Lecterns sharing a label as two rows, each keyed apart", async () => {
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      api.on(UPTIME, {
        body: uptime({
          devices: [
            { station_id: 1, label: "Front hall", shares: [100, 50, 0] },
            { station_id: 2, label: "Front hall", shares: [25, 0, 75] },
          ],
        }),
      });
      renderWithProviders(<DeviceUptime choice={MONTH} />);
      const rows = await screen.findAllByRole("row");
      expect(rows.slice(1).map((entry) => entry.textContent)).toEqual([
        "Front hall100%50%0%",
        "Front hall25%0%75%",
      ]);
      const said = errors.mock.calls.map((call) => String(call[0]));
      expect(said.filter((line) => line.includes("same key"))).toEqual([]);
    } finally {
      errors.mockRestore();
    }
  });

  it("shows the numbers when asked", async () => {
    const user = userEvent.setup();
    renderWithProviders(<DeviceUptime choice={MONTH} />);
    const button = await screen.findByRole("button", {
      name: "Show the numbers",
    });
    expect(screen.getByText("50%")).toHaveClass("sr-only");
    await user.click(button);
    expect(screen.getByText("50%")).not.toHaveClass("sr-only");
  });

  it("asks for the chosen period", async () => {
    renderWithProviders(<DeviceUptime choice={MONTH} />);
    await screen.findByText("Front hall");
    expect(api.lastCall(UPTIME)?.url).toContain("period=month");
  });

  it("says so in German when no Lectern was joined", async () => {
    api.on(UPTIME, { body: uptime({ devices: [] }) });
    renderWithProviders(<DeviceUptime choice={MONTH} />, { locale: "de" });
    expect(
      await screen.findByText(
        "In den vollen Monaten des Zeitraums war kein Lesepult verbunden.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("marks a strip that may be short", async () => {
    api.on(UPTIME, { body: uptime({ complete: false }) });
    renderWithProviders(<DeviceUptime choice={MONTH} />);
    expect(
      await screen.findByText(
        "Only the whole months inside the period are counted, so this may be short.",
      ),
    ).toBeInTheDocument();
  });
});
