/**
 * Tests for src/pages/SettingsPage/LendingSettingsPage/components/ShelfTermsSection.tsx.
 *
 * The loan terms per collection and per category on one, over the whole
 * Lending page so the gate that draws the card is read too. The grid works out
 * what each key reads from `GET /circulation` and each category's own terms;
 * an opened key draws the server's answer, opts in from the fallback it
 * answered, and clears it with one DELETE.
 */

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import {
  CollectionAccess,
  Locale,
  type CirculationOut,
  type CollectionOut,
  type ShelfTermsIn,
  type ShelfTermsOut,
  type TermsKeyOut,
} from "../../../../../src/api/generated/model";
import LendingSettingsPage from "../../../../../src/pages/SettingsPage/LendingSettingsPage";
import { mockApi, renderWithProviders, type MockApi } from "../../../../utils";
import { category } from "../../LibrarySettingsPage/feesHarness";

let api: MockApi;

const DEFAULT_RULE = {
  loan_period_days: 28,
  renewals_allowed: 2,
  max_concurrent_loans: null,
  max_open_requests: 5,
};

const WEEK: ShelfTermsIn = {
  loan_period_days: 7,
  renewals_allowed: 1,
  renew_not_before_days: null,
};
const FORTNIGHT: ShelfTermsIn = {
  loan_period_days: 14,
  renewals_allowed: 3,
  renew_not_before_days: null,
};
const MONTH: ShelfTermsIn = {
  loan_period_days: 28,
  renewals_allowed: 2,
  renew_not_before_days: null,
};

function shelf(id: number, name: string): CollectionOut {
  return { id, name, access: CollectionAccess.open };
}

function answer(
  collection: number,
  who: number | null,
  own: boolean,
  rule: ShelfTermsIn,
  source: TermsKeyOut | null = null,
): ShelfTermsOut {
  return { collection_id: collection, category_id: who, own, rule, source };
}

/** DVDs lend for a week; Staff has its own fortnight on DVDs. */
const DVDS_OWN = answer(10, null, true, WEEK);
const STAFF_ON_DVDS = answer(10, 2, true, FORTNIGHT);

/** Staff's own terms: sixty days, no renewals, a limit DVDs cannot carry. */
const STAFF_TERMS = {
  category_id: 2,
  own: true,
  rule: { ...DEFAULT_RULE, loan_period_days: 60, renewals_allowed: 0 },
};

/** What `GET /circulation` lists; a test changes it to stand for a write. */
let keyed: Pick<CirculationOut, "collections" | "cells">;

/** The whole `GET /circulation` answer, read at the time of asking. */
function policy(): CirculationOut {
  return {
    rule: DEFAULT_RULE,
    retention: {
      days: 90,
      chosen: false,
      confirmed: false,
      removable: 0,
      scheduled: true,
      library_default_days: 90,
    },
    ...keyed,
  };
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
  keyed = { collections: [DVDS_OWN], cells: [STAFF_ON_DVDS] };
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
  api.on("/api/loans/circulation", () => ({ body: policy() }), "GET");
  api.on(
    "/api/fees/categories",
    { body: [category(1, "Children"), category(2, "Staff")] },
    "GET",
  );
  api.on(
    /\/api\/loans\/circulation\/categories\/\d+$/,
    { body: { category_id: 1, own: false, rule: DEFAULT_RULE } },
    "GET",
  );
  api.on(
    /\/api\/loans\/circulation\/categories\/2$/,
    { body: STAFF_TERMS },
    "GET",
  );
  api.on(
    "/api/loans/circulation/member-category",
    { body: { category_id: null } },
    "GET",
  );
  api.on(
    "/api/collections",
    { body: [shelf(10, "DVDs"), shelf(11, "Stacks")] },
    "GET",
  );
  api.on("/api/loans/circulation/collections/10", { body: DVDS_OWN }, "GET");
  api.on(
    "/api/loans/circulation/collections/11",
    {
      body: answer(11, null, false, MONTH, {
        category_id: null,
        collection_id: null,
      }),
    },
    "GET",
  );
  api.on(
    "/api/loans/circulation/categories/2/collections/10",
    { body: STAFF_ON_DVDS },
    "GET",
  );
  api.on(
    "/api/loans/circulation/categories/1/collections/10",
    {
      body: answer(10, 1, false, WEEK, {
        category_id: null,
        collection_id: 10,
      }),
    },
    "GET",
  );
});

/** The grid's button for one key, found by what its label starts with. */
async function cell(
  name: string,
  title = "Loan terms per collection",
): Promise<HTMLElement> {
  const grid = await screen.findByRole("table", { name: title });
  return within(grid).findByRole("button", {
    name: new RegExp(`^${name}: `),
  });
}

/** The editor one key opens. */
async function editorOf(name: string): Promise<HTMLElement> {
  return screen.findByRole("region", { name });
}

/** How many times one path was asked with a GET. */
function asked(path: string): number {
  return api.calls.filter(
    (call) => call.method === "GET" && call.url.endsWith(path),
  ).length;
}

/** Whether the screen asked for any collection or any collection's terms. */
function askedAny(): boolean {
  return api.calls.some(
    (call) =>
      call.url.includes("/api/collections") ||
      call.url.includes("/api/loans/circulation/collections"),
  );
}

describe("ShelfTermsSection", () => {
  it("names on each collection where its terms come from", async () => {
    renderWithProviders(<LendingSettingsPage />);

    expect(await cell("DVDs, Every borrower")).toHaveTextContent(
      "7 days, renewals: 1",
    );
    await waitFor(async () =>
      expect(await cell("Stacks, Every borrower")).toHaveTextContent(
        "From the default terms: 28 days, renewals: 2",
      ),
    );
  });

  it("reads a cell's own terms", async () => {
    renderWithProviders(<LendingSettingsPage />);

    expect(await cell("DVDs, Staff")).toHaveTextContent("14 days, renewals: 3");
  });

  it("reads an unset cell from its collection's terms before its category's own", async () => {
    api.on(
      /\/api\/loans\/circulation\/categories\/1$/,
      { body: { ...STAFF_TERMS, category_id: 1 } },
      "GET",
    );
    renderWithProviders(<LendingSettingsPage />);

    await waitFor(async () =>
      expect(await cell("DVDs, Children")).toHaveTextContent(
        "From the terms of DVDs: 7 days, renewals: 1",
      ),
    );
  });

  it("reads an unset cell from its category's own terms where its collection has none", async () => {
    renderWithProviders(<LendingSettingsPage />);

    await waitFor(async () =>
      expect(await cell("Stacks, Staff")).toHaveTextContent(
        "From the terms of Staff: 60 days, renewals: 0",
      ),
    );
  });

  it("reads an unset cell from the default where neither its collection nor its category has terms", async () => {
    renderWithProviders(<LendingSettingsPage />);

    await waitFor(async () =>
      expect(await cell("Stacks, Children")).toHaveTextContent(
        "From the default terms: 28 days, renewals: 2",
      ),
    );
  });

  it("asks no collection's or cell's terms until a key is opened", async () => {
    renderWithProviders(<LendingSettingsPage />);

    await waitFor(async () =>
      expect(await cell("Stacks, Children")).toHaveTextContent("28 days"),
    );
    expect(
      api.calls.filter((call) => call.url.includes("/collections/")),
    ).toEqual([]);
  });

  it("labels the corner and every borrower's column", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const grid = await screen.findByRole("table", {
      name: "Loan terms per collection",
    });

    expect(
      within(grid).getByRole("columnheader", { name: "Collection" }),
    ).toBeInTheDocument();
    expect(
      within(grid).getByRole("columnheader", { name: "Every borrower" }),
    ).toBeInTheDocument();
  });

  it("states the order the keys are read in", async () => {
    renderWithProviders(<LendingSettingsPage />);

    expect(
      await screen.findByText(
        /^A loan follows the first of these that has terms set: /,
      ),
    ).toBeInTheDocument();
  });

  it("states the order the keys are read in German", async () => {
    renderWithProviders(<LendingSettingsPage />, { locale: Locale.de });

    expect(
      await screen.findByText(
        /^Eine Ausleihe folgt den ersten festgelegten Bedingungen in dieser Reihenfolge: /,
      ),
    ).toBeInTheDocument();
  });

  it("draws a cell's fallback in German", async () => {
    renderWithProviders(<LendingSettingsPage />, { locale: Locale.de });

    await waitFor(async () =>
      expect(
        await cell("Stacks, Children", "Ausleihbedingungen je Sammlung"),
      ).toHaveTextContent(
        "Aus den Standardbedingungen: 28 Tage, Verlängerungen: 2",
      ),
    );
  });

  it("prefills an opt in from the fallback the server answered and saves it as the cell's own", async () => {
    api.on(
      "/api/loans/circulation/categories/1/collections/10",
      { body: answer(10, 1, true, WEEK) },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();

    await user.click(await cell("DVDs, Children"));
    const editor = await editorOf("DVDs, Children");

    expect(
      await within(editor).findByText(
        "From the terms of DVDs: 7 days, renewals: 1",
      ),
    ).toBeInTheDocument();
    expect(
      within(editor).getByLabelText(
        "Loan period in days (blank for no due date)",
      ),
    ).toHaveValue(7);
    expect(within(editor).getByLabelText("Renewals allowed")).toHaveValue(1);
    await user.click(
      within(editor).getByRole("button", { name: "Save its terms" }),
    );

    await waitFor(() =>
      expect(
        api.lastCall(
          "/api/loans/circulation/categories/1/collections/10",
          "PUT",
        )?.body,
      ).toEqual(WEEK),
    );
  });

  it("names the built in terms where a key falls back to them", async () => {
    api.on(
      "/api/loans/circulation/collections/11",
      { body: answer(11, null, false, MONTH, null) },
      "GET",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();

    await user.click(await cell("Stacks, Every borrower"));

    expect(
      await within(await editorOf("Stacks, Every borrower")).findByText(
        "From the built in terms: 28 days, renewals: 2",
      ),
    ).toBeInTheDocument();
  });

  it("saves a collection's own terms to the collection's route", async () => {
    api.on(
      "/api/loans/circulation/collections/11",
      { body: answer(11, null, true, MONTH) },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();

    await user.click(await cell("Stacks, Every borrower"));
    const editor = await editorOf("Stacks, Every borrower");
    await user.click(
      await within(editor).findByRole("button", { name: "Save its terms" }),
    );

    await waitFor(() =>
      expect(
        api.lastCall("/api/loans/circulation/collections/11", "PUT")?.body,
      ).toEqual(MONTH),
    );
  });

  it("draws a collection's saved terms in the grid once saved", async () => {
    api.on(
      "/api/loans/circulation/collections/11",
      () => {
        keyed = {
          ...keyed,
          collections: [DVDS_OWN, answer(11, null, true, FORTNIGHT)],
        };
        return { body: answer(11, null, true, FORTNIGHT) };
      },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();

    await user.click(await cell("Stacks, Every borrower"));
    const editor = await editorOf("Stacks, Every borrower");
    fireEvent.change(
      await within(editor).findByLabelText(
        "Loan period in days (blank for no due date)",
      ),
      { target: { value: "14" } },
    );
    fireEvent.change(within(editor).getByLabelText("Renewals allowed"), {
      target: { value: "3" },
    });
    await user.click(
      within(editor).getByRole("button", { name: "Save its terms" }),
    );

    await waitFor(async () =>
      expect(await cell("Stacks, Every borrower")).toHaveTextContent(
        /^14 days, renewals: 3$/,
      ),
    );
  });

  it("offers no limit box for a collection's terms", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();

    await user.click(await cell("DVDs, Every borrower"));
    const editor = await editorOf("DVDs, Every borrower");

    await within(editor).findByLabelText("Renewals allowed");
    expect(
      within(editor).queryByLabelText(
        "Loans one patron may hold (blank for no limit)",
      ),
    ).not.toBeInTheDocument();
  });

  it("sends one DELETE when a cell's own terms are cleared", async () => {
    api.on(
      "/api/loans/circulation/categories/2/collections/10",
      { status: 204 },
      "DELETE",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();

    await user.click(await cell("DVDs, Staff"));
    const editor = await editorOf("DVDs, Staff");
    await user.click(
      await within(editor).findByRole("button", {
        name: "Clear its own terms",
      }),
    );

    await waitFor(() =>
      expect(
        api.calls
          .filter((call) => call.method === "DELETE")
          .map((call) => call.url),
      ).toEqual(["/api/loans/circulation/categories/2/collections/10"]),
    );
  });

  it("draws a cleared cell's fallback in the grid once cleared", async () => {
    api.on(
      "/api/loans/circulation/categories/2/collections/10",
      () => {
        keyed = { ...keyed, cells: [] };
        return { status: 204 };
      },
      "DELETE",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();

    await user.click(await cell("DVDs, Staff"));
    await user.click(
      await within(await editorOf("DVDs, Staff")).findByRole("button", {
        name: "Clear its own terms",
      }),
    );

    await waitFor(async () =>
      expect(await cell("DVDs, Staff")).toHaveTextContent(
        "From the terms of DVDs: 7 days, renewals: 1",
      ),
    );
  });

  it("asks an opened cell's terms again once a category's terms are saved", async () => {
    api.on(
      "/api/loans/circulation/categories/1",
      { body: { ...STAFF_TERMS, category_id: 1 } },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    const path = "/api/loans/circulation/categories/1/collections/10";
    await user.click(await cell("DVDs, Children"));
    await within(await editorOf("DVDs, Children")).findByText(/^From /);
    const before = asked(path);
    const list = await screen.findByRole("list", {
      name: "Loan terms per category",
    });
    const row = within(list).getByText("Children").closest("li");
    if (row === null) throw new Error("No row for Children");

    await user.click(
      await within(row).findByRole("button", { name: "Give it its own terms" }),
    );
    await user.click(
      within(row).getByRole("button", { name: "Save its terms" }),
    );

    await waitFor(() => expect(asked(path)).toBe(before + 1));
  });

  it("asks an opened key's terms again once the default rule is saved", async () => {
    api.on("/api/loans/circulation/rule", { body: policy() }, "PUT");
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    const path = "/api/loans/circulation/collections/10";
    await user.click(await cell("DVDs, Every borrower"));
    await within(await editorOf("DVDs, Every borrower")).findByText(
      "Its own terms",
    );
    const before = asked(path);

    fireEvent.click(screen.getByRole("button", { name: "Save the loan rule" }));

    await waitFor(() => expect(asked(path)).toBe(before + 1));
  });

  it("words the server's refusal of a retired category", async () => {
    api.on(
      "/api/loans/circulation/categories/1/collections/10",
      {
        status: 409,
        body: { detail: { message: "x", code: "category_retired" } },
      },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();

    await user.click(await cell("DVDs, Children"));
    const editor = await editorOf("DVDs, Children");
    await user.click(
      await within(editor).findByRole("button", { name: "Save its terms" }),
    );

    expect(
      await within(editor).findByText("This category is retired."),
    ).toBeInTheDocument();
  });

  it("reads a key again when its write lost to another", async () => {
    const path = "/api/loans/circulation/categories/1/collections/10";
    api.on(
      path,
      () => {
        // What won: another admin's fortnight, now the cell's own.
        api.on(path, { body: answer(10, 1, true, FORTNIGHT) }, "GET");
        return {
          status: 409,
          body: {
            detail: { message: "x", code: "terms_changed_meanwhile" },
          },
        };
      },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();

    await user.click(await cell("DVDs, Children"));
    const editor = await editorOf("DVDs, Children");
    await user.click(
      await within(editor).findByRole("button", { name: "Save its terms" }),
    );

    expect(
      await within(editor).findByRole("button", {
        name: "Clear its own terms",
      }),
    ).toBeInTheDocument();
    expect(
      within(editor).getByLabelText(
        "Loan period in days (blank for no due date)",
      ),
    ).toHaveValue(14);
  });

  it("words a write that lost to another in German", async () => {
    api.on(
      "/api/loans/circulation/categories/1/collections/10",
      {
        status: 409,
        body: {
          detail: { message: "x", code: "terms_changed_meanwhile" },
        },
      },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />, { locale: Locale.de });
    const user = userEvent.setup();

    await user.click(
      await cell("DVDs, Children", "Ausleihbedingungen je Sammlung"),
    );
    const editor = await editorOf("DVDs, Children");
    await user.click(
      await within(editor).findByRole("button", {
        name: "Bedingungen speichern",
      }),
    );

    expect(
      await within(editor).findByText(
        "Diese Bedingungen wurden inzwischen geändert und neu gelesen. Bitte prüfen und erneut speichern.",
      ),
    ).toBeInTheDocument();
  });

  it.each(["0", "1.5"])(
    "refuses a period of %s before sending it",
    async (period) => {
      renderWithProviders(<LendingSettingsPage />);
      const user = userEvent.setup();

      await user.click(await cell("DVDs, Children"));
      const editor = await editorOf("DVDs, Children");
      fireEvent.change(
        await within(editor).findByLabelText(
          "Loan period in days (blank for no due date)",
        ),
        { target: { value: period } },
      );
      await user.click(
        within(editor).getByRole("button", { name: "Save its terms" }),
      );

      expect(
        await within(editor).findByText(
          "Each box takes a whole number, the renewals from 0 and the others from 1.",
        ),
      ).toBeInTheDocument();
      expect(api.calls.some((call) => call.method === "PUT")).toBe(false);
    },
  );

  it("says so when the editor cannot read its key", async () => {
    api.on(
      "/api/loans/circulation/categories/1/collections/10",
      { status: 404, body: { detail: "Not found" } },
      "GET",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();

    await user.click(await cell("DVDs, Children"));

    expect(
      await within(await editorOf("DVDs, Children")).findByText(
        "These terms could not be read. The collection may have been removed; reload the page.",
      ),
    ).toBeInTheDocument();
  });

  it("says a cell opens the editor it controls", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    const opener = await cell("DVDs, Children");

    await user.click(opener);
    const editor = await editorOf("DVDs, Children");

    expect(opener).toHaveAttribute("aria-expanded", "true");
    expect(opener).toHaveAttribute("aria-controls", editor.id);
    expect(opener).not.toHaveAttribute("aria-pressed");
  });

  it("moves focus into the editor a cell opens", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();

    await user.click(await cell("DVDs, Children"));

    expect(
      within(await editorOf("DVDs, Children")).getByRole("heading", {
        name: "DVDs, Children",
      }),
    ).toHaveFocus();
  });

  it("returns focus to the cell once the editor is closed", async () => {
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    const opener = await cell("DVDs, Children");

    await user.click(opener);
    await user.click(
      within(await editorOf("DVDs, Children")).getByRole("button", {
        name: "Close",
      }),
    );

    expect(opener).toHaveFocus();
  });

  it("returns focus to the cell once its terms are saved", async () => {
    api.on(
      "/api/loans/circulation/categories/1/collections/10",
      { body: answer(10, 1, true, WEEK) },
      "PUT",
    );
    renderWithProviders(<LendingSettingsPage />);
    const user = userEvent.setup();
    const opener = await cell("DVDs, Children");

    await user.click(opener);
    await user.click(
      await within(await editorOf("DVDs, Children")).findByRole("button", {
        name: "Save its terms",
      }),
    );

    await waitFor(() => expect(opener).toHaveFocus());
  });
});

describe("where the terms per collection are drawn", () => {
  it("is absent in a household and asks nothing", async () => {
    stubFlags(false);
    renderWithProviders(<LendingSettingsPage />);

    await screen.findByRole("heading", { name: "Circulation desk" });
    expect(
      screen.queryByRole("heading", { name: "Loan terms per collection" }),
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
      screen.queryByRole("heading", { name: "Loan terms per collection" }),
    ).not.toBeInTheDocument();
    expect(askedAny()).toBe(false);
  });

  it("is drawn in German", async () => {
    renderWithProviders(<LendingSettingsPage />, { locale: Locale.de });

    expect(
      await screen.findByRole("heading", {
        name: "Ausleihbedingungen je Sammlung",
      }),
    ).toBeInTheDocument();
  });
});
