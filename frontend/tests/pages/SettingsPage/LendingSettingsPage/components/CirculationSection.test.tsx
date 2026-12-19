/**
 * The desk's policy card: a period that deletes sooner is confirmed by its
 * count, the period in force is said in a sentence, and the rule is saved as
 * typed.
 */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import LendingSettingsPage from "../../../../../src/pages/SettingsPage/LendingSettingsPage";
import { mockApi, renderWithProviders, type MockApi } from "../../../../utils";

let api: MockApi;

const POLICY = {
  collections: [],
  cells: [],
  rule: {
    loan_period_days: 28,
    renewals_allowed: 2,
    max_concurrent_loans: null,
    max_open_requests: 5,
    pickup_hold_days: 3,
  },
  retention: {
    days: 90,
    chosen: false,
    confirmed: false,
    removable: 4,
    scheduled: true,
    library_default_days: 90,
  },
};

function withRetention(retention: Partial<typeof POLICY.retention>) {
  api.on(
    "/api/loans/circulation",
    { body: { ...POLICY, retention: { ...POLICY.retention, ...retention } } },
    "GET",
  );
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
  api.on("/api/loans/circulation", { body: POLICY }, "GET");
});

describe("CirculationSection", () => {
  it("shows the count a retention period deletes and sends it back to confirm", async () => {
    api.on(
      "/api/loans/circulation/retention",
      {
        status: 409,
        body: {
          detail: { message: "x", code: "retention_unconfirmed", count: 4 },
        },
      },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "Save the retention period" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Returned loans this period deletes: 4.",
    );
    api.on("/api/loans/circulation/retention", { body: POLICY }, "PUT");
    await user.click(screen.getByRole("button", { name: "Apply this period" }));
    expect(
      api.lastCall("/api/loans/circulation/retention", "PUT")?.body,
    ).toEqual({
      days: 90,
      confirm_count: 4,
    });
  });

  it("says a period of one day in the singular", async () => {
    withRetention({ days: 1, chosen: true, confirmed: true });
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText("Returned loans are kept for 1 day."),
    ).toBeInTheDocument();
  });

  it("says when nothing deletes returned loans on a schedule", async () => {
    withRetention({ scheduled: false });
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText(/nothing deletes them on a schedule/),
    ).toBeInTheDocument();
  });

  it("saves a blank loan period as no due date, keeping the days a copy waits", async () => {
    api.on("/api/loans/circulation/rule", { body: POLICY }, "PUT");
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    await user.clear(
      await screen.findByLabelText(
        "Loan period in days (blank for no due date)",
      ),
    );
    await user.click(
      screen.getByRole("button", { name: "Save the loan rule" }),
    );

    expect(api.lastCall("/api/loans/circulation/rule", "PUT")?.body).toEqual({
      loan_period_days: null,
      renewals_allowed: 2,
      max_concurrent_loans: null,
      max_open_requests: 5,
      pickup_hold_days: 3,
      renew_not_before_days: null,
      hard_due_on: null,
      overdue_block_at: null,
      suspension_days_per_late_day: null,
      suspension_max_days: null,
      auto_renews: false,
    });
  });

  it("saves the open request limit typed in its box", async () => {
    api.on("/api/loans/circulation/rule", { body: POLICY }, "PUT");
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    const box = await screen.findByLabelText(
      "Requests one patron may have open (blank for no limit)",
    );
    await user.clear(box);
    await user.type(box, "3");
    await user.click(
      screen.getByRole("button", { name: "Save the loan rule" }),
    );

    expect(
      api.lastCall("/api/loans/circulation/rule", "PUT")?.body,
    ).toMatchObject({ max_open_requests: 3 });
  });
});
