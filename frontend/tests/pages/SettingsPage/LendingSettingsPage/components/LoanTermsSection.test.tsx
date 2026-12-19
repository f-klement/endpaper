/**
 * Tests for src/pages/SettingsPage/LendingSettingsPage/components/LoanTermsSection.tsx.
 *
 * The loan terms per patron category, over the whole Lending page so the
 * gate that draws the card is read too: an admin in library mode alone.
 * Which terms apply is the server's answer; the card draws it, opts a
 * category in from the default it answered, and clears it back.
 */

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import {
  Locale,
  type LoanRuleIn,
  type PatronCategoryOut,
} from "../../../../../src/api/generated/model";
import LendingSettingsPage from "../../../../../src/pages/SettingsPage/LendingSettingsPage";
import {
  heldOpen,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../../../utils";
import { category } from "../../LibrarySettingsPage/feesHarness";

let api: MockApi;

const DEFAULT_RULE: LoanRuleIn = {
  loan_period_days: 28,
  renewals_allowed: 2,
  max_concurrent_loans: null,
  max_open_requests: 5,
  renew_not_before_days: null,
  hard_due_on: null,
  overdue_block_at: null,
  suspension_days_per_late_day: null,
  suspension_max_days: null,
  auto_renews: false,
};

const STAFF_RULE: LoanRuleIn = {
  loan_period_days: 60,
  renewals_allowed: 5,
  max_concurrent_loans: 20,
  max_open_requests: 5,
};

const POLICY = {
  rule: DEFAULT_RULE,
  collections: [],
  cells: [],
  retention: {
    days: 90,
    chosen: false,
    confirmed: false,
    removable: 0,
    scheduled: true,
    library_default_days: 90,
  },
};

const RETIRED: PatronCategoryOut = {
  ...category(3, "Former staff"),
  retired_at: "2026-11-20T00:00:00Z",
};

function terms(id: number, own: boolean, rule = DEFAULT_RULE) {
  return { category_id: id, own, rule };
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
  // Registered first: a later, longer path wins over this prefix.
  api.on("/api/loans/circulation", { body: POLICY }, "GET");
  api.on(
    "/api/fees/categories",
    { body: [category(1, "Children"), category(2, "Staff"), RETIRED] },
    "GET",
  );
  api.on(
    "/api/loans/circulation/categories/1",
    { body: terms(1, false) },
    "GET",
  );
  api.on(
    "/api/loans/circulation/categories/2",
    { body: terms(2, true, STAFF_RULE) },
    "GET",
  );
  api.on(
    "/api/loans/circulation/member-category",
    { body: { category_id: null } },
    "GET",
  );
  // The terms per collection share the page; none here.
  api.on("/api/collections", { body: [] }, "GET");
});

/** The list item of one category, found by its name. */
async function rowOf(name: string): Promise<HTMLElement> {
  const list = await screen.findByRole("list", {
    name: "Loan terms per category",
  });
  const item = within(list).getByText(name).closest("li");
  if (item === null) throw new Error(`No row for ${name}`);
  return item;
}

describe("LoanTermsSection", () => {
  it("shows on each row whether the category has its own terms or the default", async () => {
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await within(await rowOf("Children")).findByText("The default terms"),
    ).toBeInTheDocument();
    expect(
      await within(await rowOf("Staff")).findByText("Its own terms"),
    ).toBeInTheDocument();
  });

  it("lists no retired category", async () => {
    renderWithProviders(<LendingSettingsPage />);

    await rowOf("Children");
    expect(screen.queryByText("Former staff")).not.toBeInTheDocument();
  });

  it("prefills an opt in from the default terms and saves them as the category's own", async () => {
    api.on(
      "/api/loans/circulation/categories/1",
      { body: terms(1, true) },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    const row = await rowOf("Children");

    await user.click(
      await within(row).findByRole("button", { name: "Give it its own terms" }),
    );
    expect(
      within(row).getByLabelText("Loan period in days (blank for no due date)"),
    ).toHaveValue(28);
    expect(within(row).getByLabelText("Renewals allowed")).toHaveValue(2);
    await user.click(
      within(row).getByRole("button", { name: "Save its terms" }),
    );

    await waitFor(() =>
      expect(
        api.lastCall("/api/loans/circulation/categories/1", "PUT")?.body,
      ).toEqual(DEFAULT_RULE),
    );
    expect(await within(row).findByText("Its own terms")).toBeInTheDocument();
  });

  it("opens a category's own terms prefilled from them, not from the default", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    const row = await rowOf("Staff");

    await user.click(
      await within(row).findByRole("button", { name: "Change its terms" }),
    );

    expect(
      within(row).getByLabelText("Loan period in days (blank for no due date)"),
    ).toHaveValue(60);
    expect(within(row).getByLabelText("Renewals allowed")).toHaveValue(5);
  });

  it("returns a category to the default terms when its own are cleared", async () => {
    api.on("/api/loans/circulation/categories/2", { status: 204 }, "DELETE");
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    const row = await rowOf("Staff");
    const clear = await within(row).findByRole("button", {
      name: "Return to the default",
    });
    // What the server answers once the row is gone; only a fetch after the
    // delete reads it.
    api.on(
      "/api/loans/circulation/categories/2",
      { body: terms(2, false) },
      "GET",
    );

    await user.click(clear);

    expect(
      api.lastCall("/api/loans/circulation/categories/2", "DELETE"),
    ).toBeDefined();
    expect(
      await within(row).findByText("The default terms"),
    ).toBeInTheDocument();
  });

  it("asks every category's terms again once the default rule is saved", async () => {
    api.on("/api/loans/circulation/rule", { body: POLICY }, "PUT");
    renderWithProviders(<LendingSettingsPage />);
    await within(await rowOf("Children")).findByText("The default terms");
    const asked = () =>
      api.calls.filter(
        (call) =>
          call.method === "GET" &&
          call.url.endsWith("/api/loans/circulation/categories/1"),
      ).length;
    const before = asked();

    fireEvent.click(screen.getByRole("button", { name: "Save the loan rule" }));

    await waitFor(() => expect(asked()).toBe(before + 1));
  });
});

describe("the members' category picker", () => {
  it("offers the default and every category not retired", async () => {
    renderWithProviders(<LendingSettingsPage />);

    const picker = await screen.findByRole("combobox", {
      name: "Category members and admins borrow under",
    });
    expect(
      within(picker)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["The default terms", "Children", "Staff"]);
  });

  it("names the category picked", async () => {
    api.on(
      "/api/loans/circulation/member-category",
      { body: { category_id: 2 } },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);

    fireEvent.change(
      await screen.findByRole("combobox", {
        name: "Category members and admins borrow under",
      }),
      { target: { value: "2" } },
    );

    await waitFor(() =>
      expect(
        api.lastCall("/api/loans/circulation/member-category", "PUT")?.body,
      ).toEqual({ category_id: 2 }),
    );
  });

  it("returns members to the default terms when the default is picked back", async () => {
    api.on(
      "/api/loans/circulation/member-category",
      { body: { category_id: 2 } },
      "GET",
    );
    api.on(
      "/api/loans/circulation/member-category",
      { body: { category_id: null } },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);
    const picker = await screen.findByRole("combobox", {
      name: "Category members and admins borrow under",
    });
    await waitFor(() => expect(picker).toHaveValue("2"));

    fireEvent.change(picker, { target: { value: "" } });

    await waitFor(() =>
      expect(
        api.lastCall("/api/loans/circulation/member-category", "PUT")?.body,
      ).toEqual({ category_id: null }),
    );
  });

  it("says so in the reader's language when the category picked is gone", async () => {
    api.on(
      "/api/loans/circulation/member-category",
      { status: 404, body: { detail: "Category not found." } },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);

    fireEvent.change(
      await screen.findByRole("combobox", {
        name: "Category members and admins borrow under",
      }),
      { target: { value: "1" } },
    );

    expect(
      await screen.findByText(
        "That category no longer exists. Reload the page for the current list.",
      ),
    ).toBeInTheDocument();
  });

  it("says so when the server refuses a retired category", async () => {
    api.on(
      "/api/loans/circulation/member-category",
      {
        status: 409,
        body: {
          detail: { message: "x", code: "category_retired" },
        },
      },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);

    fireEvent.change(
      await screen.findByRole("combobox", {
        name: "Category members and admins borrow under",
      }),
      { target: { value: "1" } },
    );

    expect(
      await screen.findByText("This category is retired."),
    ).toBeInTheDocument();
  });
});

describe("where the card is drawn", () => {
  const ASKED = [
    "/api/fees/categories",
    "/api/loans/circulation/categories",
    "/api/loans/circulation/member-category",
  ];
  const askedAny = () =>
    api.calls.some((call) => ASKED.some((path) => call.url.includes(path)));

  it("is absent in a household and asks nothing", async () => {
    stubFlags(false);
    renderWithProviders(<LendingSettingsPage />);

    await screen.findByRole("heading", { name: "Circulation desk" });
    expect(
      screen.queryByRole("heading", { name: "Loan terms per category" }),
    ).not.toBeInTheDocument();
    expect(askedAny()).toBe(false);
  });

  it("is absent for a member and asks nothing", async () => {
    api.on(
      /\/api\/settings$/,
      { status: 403, body: { detail: "Admins only" } },
      "GET",
    );
    renderWithProviders(<LendingSettingsPage />);

    await screen.findByText("Only an admin can change these.");
    expect(
      screen.queryByRole("heading", { name: "Loan terms per category" }),
    ).not.toBeInTheDocument();
    expect(askedAny()).toBe(false);
  });

  it("is drawn in German", async () => {
    renderWithProviders(<LendingSettingsPage />, { locale: Locale.de });

    expect(
      await screen.findByRole("heading", {
        name: "Ausleihbedingungen je Kategorie",
      }),
    ).toBeInTheDocument();
  });
});

describe("while the category list is out", () => {
  it("draws neither the picker, the none line nor a row", async () => {
    const held = heldOpen();
    api.on("/api/fees/categories", held.respond, "GET");
    api.on(
      "/api/loans/circulation/member-category",
      { body: { category_id: 2 } },
      "GET",
    );
    renderWithProviders(<LendingSettingsPage />);

    await screen.findByRole("heading", { name: "Loan terms per category" });
    await waitFor(() =>
      expect(
        api.calls.some((call) => call.url.includes("member-category")),
      ).toBe(true),
    );
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(
      screen.queryByText(/No patron categories yet/),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Children")).not.toBeInTheDocument();
    held.release({
      body: [category(1, "Children"), category(2, "Staff"), RETIRED],
    });
    expect(await screen.findByRole("combobox")).toHaveValue("2");
  });
});
