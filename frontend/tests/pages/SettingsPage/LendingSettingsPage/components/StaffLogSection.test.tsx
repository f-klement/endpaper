/**
 * Tests for src/pages/SettingsPage/LendingSettingsPage/components/StaffLogSection.tsx.
 *
 * The staff action log over the whole Lending page, so its gate is read too:
 * each entry as a sentence, a withheld value never shown, a page at a time.
 */

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import type { StaffActionOut } from "../../../../../src/api/generated/model";
import LendingSettingsPage from "../../../../../src/pages/SettingsPage/LendingSettingsPage";
import { mockApi, renderWithProviders, type MockApi } from "../../../../utils";

let api: MockApi;

const LOG = "/api/patrons/actions";

function entry(fields: Partial<StaffActionOut>): StaffActionOut {
  return {
    id: 1,
    at: "2026-12-08T12:00:00Z",
    by: "kim",
    action: "patron_edited",
    patron_id: 4,
    loan_id: null,
    field: null,
    before: null,
    after: null,
    withheld: false,
    ...fields,
  };
}

function withLog(items: StaffActionOut[], total = items.length) {
  api.on(LOG, { body: { items, total, page: 1, page_size: 50 } }, "GET");
}

function stubFlags(libraryMode: boolean) {
  api.on("/api/settings/features", {
    body: {
      goodreads_lookup_enabled: false,
      default_locale: "en",
      library_mode: libraryMode,
    },
  });
}

beforeEach(() => {
  api = mockApi();
  stubFlags(true);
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

describe("StaffLogSection", () => {
  it("reads a due date edit as who moved it from which date to which", async () => {
    withLog([
      entry({
        action: "due_date_edited",
        loan_id: 9,
        field: "due_at",
        before: "2026-12-20T12:00:00Z",
        after: "2027-01-03T12:00:00Z",
      }),
    ]);
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText(
        "kim moved the due date of loan 9 from 12/20/2026 to 1/3/2027.",
      ),
    ).toBeInTheDocument();
  });

  it("names a withheld field by its label and never a value", async () => {
    withLog([entry({ field: "surname", withheld: true })]);
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText(
        "kim changed Surname of patron 4. The value is not kept.",
      ),
    ).toBeInTheDocument();
  });

  it("reads a switch as on or off", async () => {
    withLog([entry({ field: "fee_exempt", before: "false", after: "true" })]);
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText(
        "kim changed No fees of patron 4 from off to on.",
      ),
    ).toBeInTheDocument();
  });

  it.each([
    [{ action: "patron_created" }, "kim registered patron 4."],
    [{ action: "account_closed" }, "kim closed the account of patron 4."],
    [{ action: "loan_returned", loan_id: 9 }, "kim took back loan 9."],
    [
      {
        action: "loan_renewed",
        loan_id: 9,
        field: "due_at",
        before: "2026-12-20T12:00:00Z",
        after: "2027-01-03T12:00:00Z",
      },
      "kim renewed loan 9, moving its due date from 12/20/2026 to 1/3/2027.",
    ],
    [
      {
        action: "setting_changed",
        field: "loan_retention_days",
        before: null,
        after: "30",
      },
      "kim changed the setting loan_retention_days from for ever to 30.",
    ],
    [
      { action: "setting_changed", field: "google_books_enabled" },
      "kim changed the setting google_books_enabled. The value is not kept.",
    ],
    [
      { action: "setting_changed", field: "PUT /api/fees/settings" },
      "kim changed settings by PUT /api/fees/settings.",
    ],
    [
      { action: "inventory_taken" as StaffActionOut["action"] },
      "kim did something this version cannot show.",
    ],
  ] satisfies [Partial<StaffActionOut>, string][])(
    "reads %o as its sentence",
    async (fields, text) => {
      withLog([entry({ patron_id: 4, ...fields })]);
      renderWithProviders(<LendingSettingsPage />);

      expect(await screen.findByText(text)).toBeInTheDocument();
    },
  );

  it("asks for the older page", async () => {
    withLog([entry({ action: "patron_erased" })], 51);
    renderWithProviders(<LendingSettingsPage />);
    await screen.findByText("kim erased patron 4.");

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Older" }));

    await waitFor(() =>
      expect(api.calls.some((call) => call.url.includes("page=2"))).toBe(true),
    );
  });

  it("is absent in a household and asks nothing", async () => {
    stubFlags(false);
    renderWithProviders(<LendingSettingsPage />);

    await screen.findByRole("heading", { name: "Loan statistics" });
    expect(
      screen.queryByRole("heading", { name: "Staff action log" }),
    ).not.toBeInTheDocument();
    expect(api.calls.some((call) => call.url.includes(LOG))).toBe(false);
  });
});
