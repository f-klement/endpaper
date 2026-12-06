/** Tests for src/pages/LibraryStatisticsPage/components/VisitsEntry.tsx: the visits typed in or imported. */

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import {
  Locale,
  type StatisticsVisitsYearOut,
} from "../../../../src/api/generated/model";
import VisitsEntry from "../../../../src/pages/LibraryStatisticsPage/components/VisitsEntry";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const VISITS = "/api/statistics/visits";

let api: MockApi;

function year(
  months: Partial<StatisticsVisitsYearOut["months"][number]>[] = [],
): StatisticsVisitsYearOut {
  return {
    year: 2026,
    months: Array.from({ length: 12 }, (_, index) => ({
      month: index + 1,
      whole: null,
      days: 0,
      counted: 0,
      ...months[index],
    })),
    days: [],
  };
}

const REFUSED_WHOLE = {
  status: 409,
  body: {
    detail: {
      message: "2026-10 is counted as one total; remove it to count its days.",
      code: "month_counted_whole",
    },
  },
};

beforeEach(() => {
  api = mockApi();
  api.on(VISITS, { body: year([{ whole: 900 }]) });
});

async function typeADay(day: string, visits: string) {
  const user = userEvent.setup();
  const form = (await screen.findByText("Visits on one day")).closest(
    "form",
  ) as HTMLElement;
  fireEvent.change(within(form).getByLabelText("Day"), {
    target: { value: day },
  });
  await user.type(within(form).getByLabelText("Visits"), visits);
  await user.click(within(form).getByRole("button", { name: "Save" }));
}

describe("VisitsEntry", () => {
  it("lists each month's whole total, and none where it was not typed in whole", async () => {
    renderWithProviders(<VisitsEntry thisYear={2026} />);
    const january = (
      await screen.findByRole("cell", { name: "January" })
    ).closest("tr");
    const february = screen
      .getByRole("cell", { name: "February" })
      .closest("tr");
    expect(january).toHaveTextContent("900");
    expect(february).toHaveTextContent("not entered");
  });

  it("asks for the year shown", async () => {
    renderWithProviders(<VisitsEntry thisYear={2026} />);
    await screen.findByText("January");
    expect(api.lastCall(VISITS)?.url).toContain("year=2026");
  });

  it("asks for another year once one is typed", async () => {
    renderWithProviders(<VisitsEntry thisYear={2026} />);
    await screen.findByText("January");
    fireEvent.change(screen.getByLabelText("Year"), {
      target: { value: "2024" },
    });
    await waitFor(() =>
      expect(api.lastCall(VISITS)?.url).toContain("year=2024"),
    );
  });

  it("keeps the year shown while the one typed is before 1900", async () => {
    renderWithProviders(<VisitsEntry thisYear={2026} />);
    await screen.findByText("January");
    fireEvent.change(screen.getByLabelText("Year"), {
      target: { value: "1850" },
    });
    expect(screen.getByLabelText("Year")).toHaveValue(2026);
    expect(api.lastCall(VISITS)?.url).toContain("year=2026");
  });

  it("puts a day's visits typed in", async () => {
    api.on(`${VISITS}/days/`, { body: year() }, "PUT");
    renderWithProviders(<VisitsEntry thisYear={2026} />);
    await typeADay("2026-11-02", "41");
    const sent = api.lastCall(`${VISITS}/days/2026-11-02`, "PUT");
    expect(sent?.body).toEqual({ visits: 41 });
  });

  it("names the refusal of a day in a month counted whole", async () => {
    api.on(`${VISITS}/days/`, REFUSED_WHOLE, "PUT");
    renderWithProviders(<VisitsEntry thisYear={2026} />);
    await typeADay("2026-10-02", "41");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This month is counted as one total. Remove the total to count its days.",
    );
  });

  it("names the refusal in German", async () => {
    api.on(`${VISITS}/days/`, REFUSED_WHOLE, "PUT");
    renderWithProviders(<VisitsEntry thisYear={2026} />, {
      locale: Locale.de,
    });
    const user = userEvent.setup();
    const form = (await screen.findByText("Besuche an einem Tag")).closest(
      "form",
    ) as HTMLElement;
    fireEvent.change(within(form).getByLabelText("Tag"), {
      target: { value: "2026-10-02" },
    });
    await user.type(within(form).getByLabelText("Besuche"), "41");
    await user.click(within(form).getByRole("button", { name: "Speichern" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Dieser Monat ist als eine Summe erfasst.",
    );
  });

  it("removes a month's whole total", async () => {
    api.on(`${VISITS}/months/2026/1`, { body: year() }, "DELETE");
    const user = userEvent.setup();
    renderWithProviders(<VisitsEntry thisYear={2026} />);
    await user.click(
      await screen.findByRole("button", {
        name: "Remove the total for January",
      }),
    );
    expect(api.lastCall(`${VISITS}/months/2026/1`, "DELETE")).toBeDefined();
  });

  it("sends a counter's file and says what it set", async () => {
    api.on(
      `${VISITS}/import`,
      { body: { days: 2, first: "2026-11-02", last: "2026-11-03" } },
      "POST",
    );
    const user = userEvent.setup();
    renderWithProviders(<VisitsEntry thisYear={2026} />);
    const file = new File(["2026-11-02,4\n2026-11-03,5\n"], "counter.csv", {
      type: "text/csv",
    });
    await user.upload(
      await screen.findByLabelText(/^Import a door counter's file/),
      file,
    );
    expect(await screen.findByRole("status")).toHaveTextContent(
      "2 days set, from 11/2/2026 to 11/3/2026.",
    );
    const sent = api.lastCall(`${VISITS}/import`, "POST")?.body as FormData;
    expect((sent.get("file") as File).name).toBe("counter.csv");
  });

  it("shows the server's sentence for a file it refused", async () => {
    api.on(
      `${VISITS}/import`,
      {
        status: 400,
        body: { detail: "Line 2 is not a day as YYYY-MM-DD and a count." },
      },
      "POST",
    );
    const user = userEvent.setup();
    renderWithProviders(<VisitsEntry thisYear={2026} />);
    await user.upload(
      await screen.findByLabelText(/^Import a door counter's file/),
      new File(["x"], "counter.csv", { type: "text/csv" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Line 2 is not a day as YYYY-MM-DD and a count.",
    );
  });
});
