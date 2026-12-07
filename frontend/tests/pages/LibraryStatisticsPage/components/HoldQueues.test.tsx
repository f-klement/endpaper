/** Tests for src/pages/LibraryStatisticsPage/components/HoldQueues.tsx: the titles waited for now. */

import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import type { StatisticsQueuesOut } from "../../../../src/api/generated/model";
import HoldQueues from "../../../../src/pages/LibraryStatisticsPage/components/HoldQueues";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const QUEUES = "/api/statistics/queues";

let api: MockApi;

function queues(
  titles: StatisticsQueuesOut["titles"],
  total = titles.length,
): StatisticsQueuesOut {
  return { total, buy_ratio: 3, titles };
}

const WANTED = {
  instance_id: 1,
  title: "Wanted",
  waiting: 4,
  copies: 1,
  buy_signal: true,
};
const CALM = {
  instance_id: 2,
  title: "Calm",
  waiting: 1,
  copies: 2,
  buy_signal: false,
};

beforeEach(() => {
  api = mockApi();
  api.on(QUEUES, { body: queues([WANTED, CALM]) });
});

describe("HoldQueues", () => {
  it("lists the titles in the order the server sent, marking a buy signal", async () => {
    renderWithProviders(<HoldQueues />);
    const rows = await screen.findAllByRole("row");
    expect(rows.slice(1).map((entry) => entry.textContent)).toEqual([
      "Wanted413 or more per copy",
      "Calm12",
    ]);
  });

  it("says how many queues there are past the rows sent", async () => {
    api.on(QUEUES, { body: queues([WANTED], 250) });
    renderWithProviders(<HoldQueues />);
    expect(
      await screen.findByText("The 1 longest of 250 queues."),
    ).toBeInTheDocument();
  });

  it("says so when nobody waits", async () => {
    api.on(QUEUES, { body: queues([]) });
    renderWithProviders(<HoldQueues />);
    expect(
      await screen.findByText("Nobody waits for a title."),
    ).toBeInTheDocument();
  });

  it("reports a failure instead of an empty table", async () => {
    api.on(QUEUES, { status: 500, body: { detail: "down" } });
    renderWithProviders(<HoldQueues />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});
