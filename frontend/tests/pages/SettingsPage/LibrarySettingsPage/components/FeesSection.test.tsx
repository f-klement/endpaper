/**
 * Tests for src/pages/SettingsPage/LibrarySettingsPage/components/FeesSection.tsx.
 *
 * The settings form and the categories list. A retire the server refuses
 * changed nothing, so the row stays and the sentence says how many patrons
 * are in the way; and the lending limit is an amount in a currency, so it is
 * offered only once one is stored.
 */

import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Locale } from "../../../../../src/api/generated/model";
import { mockApi, renderWithProviders, type MockApi } from "../../../../utils";
import { category, EUR_SETTINGS, Fees, stubFees } from "../feesHarness";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
});

const NO_CURRENCY = {
  ...EUR_SETTINGS,
  enabled: false,
  in_force: false,
  currency: null,
  currency_exponent: null,
};

describe("FeesSection", () => {
  it("keeps a category in use and says how many patrons are in it", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    stubFees(api, { categories: [category(1, "Children", 3)] });
    api.on(
      "/api/fees/categories/1/retire",
      {
        status: 409,
        body: {
          detail: {
            message: "Category in use",
            code: "category_in_use",
            count: 3,
          },
        },
      },
      "POST",
    );
    renderWithProviders(<Fees />);

    fireEvent.click(await screen.findByRole("button", { name: "Retire" }));

    expect(
      await screen.findByText(
        "3 patrons are in this category. Move them to another first; nothing was changed.",
      ),
    ).toBeInTheDocument();
    // The row stays, with its count and its button.
    expect(screen.getByText("3 patrons")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retire" })).toBeInTheDocument();
  });

  it("says a category members borrow under is not retired", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    stubFees(api, { categories: [category(1, "Staff")] });
    api.on(
      "/api/fees/categories/1/retire",
      {
        status: 409,
        body: { detail: { message: "x", code: "category_for_members" } },
      },
      "POST",
    );
    renderWithProviders(<Fees />);

    fireEvent.click(await screen.findByRole("button", { name: "Retire" }));

    expect(
      await screen.findByText(
        "Members and admins borrow under this category. Name another for them under Lending first; nothing was changed.",
      ),
    ).toBeInTheDocument();
  });

  it("links the categories to their loan terms under Lending", async () => {
    stubFees(api, { categories: [category(1, "Children")] });
    const rendered = renderWithProviders(<Fees />);

    fireEvent.click(
      await screen.findByRole("link", {
        name: "Set each category's loan terms under Lending.",
      }),
    );

    expect(rendered.path()).toBe("/settings/lending");
  });

  it("does not retire a category when the confirmation is declined", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    stubFees(api, { categories: [category(1, "Children")] });
    renderWithProviders(<Fees />);

    fireEvent.click(await screen.findByRole("button", { name: "Retire" }));

    expect(api.lastCall("/api/fees/categories/1/retire")).toBeUndefined();
  });

  it("says another category already has a name it refuses as taken", async () => {
    stubFees(api, { categories: [category(1, "Children")] });
    api.on(
      "/api/fees/categories",
      {
        status: 409,
        body: {
          detail: { message: "Name taken", code: "category_name_taken" },
        },
      },
      "POST",
    );
    renderWithProviders(<Fees />);

    fireEvent.change(await screen.findByLabelText("New category"), {
      target: { value: "Children" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(
      await screen.findByText("Another category already has this name."),
    ).toBeInTheDocument();
  });

  it("words how many patrons each category holds", async () => {
    stubFees(api, {
      categories: [category(1, "Children", 1), category(2, "Staff", 4)],
    });
    renderWithProviders(<Fees />);

    expect(await screen.findByText("1 patron")).toBeInTheDocument();
    expect(screen.getByText("4 patrons")).toBeInTheDocument();
  });

  it("offers no time zone, which the library profile holds", async () => {
    stubFees(api, { settings: NO_CURRENCY });
    renderWithProviders(<Fees />);

    expect(await screen.findByLabelText(/^Currency/)).toBeInTheDocument();
    expect(
      screen.queryByRole("textbox", { name: /time zone/i }),
    ).not.toBeInTheDocument();
  });

  it("offers the lending limit only once a currency is stored", async () => {
    stubFees(api, { settings: NO_CURRENCY });
    renderWithProviders(<Fees />);

    expect(
      await screen.findByText(
        "Save a currency first: the lending limit is an amount in it.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText(/^Lending limit/)).not.toBeInTheDocument();
  });

  it("takes the lending limit away while a typed currency is not yet saved", async () => {
    stubFees(api);
    renderWithProviders(<Fees />);

    fireEvent.change(await screen.findByLabelText(/^Currency/), {
      target: { value: "usd" },
    });

    expect(screen.queryByLabelText(/^Lending limit/)).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "Save a currency first: the lending limit is an amount in it.",
      ),
    ).toBeInTheDocument();
  });

  it("saves a German lending limit in minor units", async () => {
    stubFees(api);
    api.on(
      "/api/fees/settings",
      { body: { ...EUR_SETTINGS, block_at_minor: 150 } },
      "PUT",
    );
    renderWithProviders(<Fees />, { locale: Locale.de });

    fireEvent.change(await screen.findByLabelText(/^Ausleihgrenze/), {
      target: { value: "1,50" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() =>
      expect(api.lastCall("/api/fees/settings", "PUT")?.body).toEqual({
        enabled: true,
        currency: "EUR",
        block_at_minor: 150,
      }),
    );
  });

  it("refuses an English lending limit written with a comma", async () => {
    stubFees(api);
    renderWithProviders(<Fees />);

    fireEvent.change(await screen.findByLabelText(/^Lending limit/), {
      target: { value: "1,50" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(
      await screen.findByText(/This amount cannot be read/),
    ).toBeInTheDocument();
    expect(api.lastCall("/api/fees/settings", "PUT")).toBeUndefined();
  });
});
