/**
 * The loan statistics card: a year by month and by copy, another year on
 * request, and a copy with no title named by its number alone.
 */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import LendingSettingsPage from "../../../../../src/pages/SettingsPage/LendingSettingsPage";
import { mockApi, renderWithProviders, type MockApi } from "../../../../utils";

let api: MockApi;

const COUNT = { issued: 3, renewed: 1, returned_late: 0 };

const STATISTICS = {
  years: [
    { year: 2025, ...COUNT },
    { year: 2016, issued: 1, renewed: 0, returned_late: 1 },
  ],
  year: 2025,
  months: [{ month: 3, ...COUNT }],
  items: [
    { book_id: 7, title: "Momo", ...COUNT },
    { book_id: 9, title: null, issued: 1, renewed: 0, returned_late: 0 },
  ],
};

function withStatistics(body: object, seen: string[] = []) {
  api.on(
    "/api/loans/circulation/statistics",
    (url) => {
      seen.push(url);
      return { body };
    },
    "GET",
  );
  return seen;
}

beforeEach(() => {
  api = mockApi();
  api.on("/api/settings/features", {
    body: { goodreads_lookup_enabled: false, default_locale: "en" },
  });
  api.on(/\/api\/settings$/, {
    body: {
      google_books_enabled: false,
      google_books_api_key_preview: "",
      has_google_books_api_key: false,
      goodreads_lookup_enabled: false,
      default_locale: "en",
    },
  });
});

describe("CirculationStatisticsSection", () => {
  it("names each month and each copy of the year with its counts", async () => {
    withStatistics(STATISTICS);
    renderWithProviders(<LendingSettingsPage />);

    const months = await screen.findByRole("table", { name: "By month" });
    expect(
      within(months).getByRole("row", { name: "Mar 2025 3 1 0" }),
    ).toBeInTheDocument();
    const items = screen.getByRole("table", { name: "Most loaned copies" });
    expect(
      within(items).getByRole("row", { name: "Momo 3 1 0" }),
    ).toBeInTheDocument();
  });

  it("names a copy with no title by its number alone", async () => {
    withStatistics(STATISTICS);
    renderWithProviders(<LendingSettingsPage />);

    expect(await screen.findByText("An unnamed copy (#9)")).toBeInTheDocument();
  });

  it("asks for the year picked", async () => {
    const seen = withStatistics(STATISTICS);
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("Year"), "2016");

    await screen.findByRole("table", { name: "By month" });
    expect(seen.some((url) => url.includes("year=2016"))).toBe(true);
  });

  it("says when nothing has been counted yet", async () => {
    withStatistics({ years: [], year: null, months: [], items: [] });
    renderWithProviders(<LendingSettingsPage />);

    expect(await screen.findByText(/Nothing counted yet/)).toBeInTheDocument();
  });
});
