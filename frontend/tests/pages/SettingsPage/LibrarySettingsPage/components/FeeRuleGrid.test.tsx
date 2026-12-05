/**
 * Tests for src/pages/SettingsPage/LibrarySettingsPage/components/FeeRuleGrid.tsx.
 *
 * A cell with no rule of its own is charged as the next one, so the grid
 * says which; and "make free" and "remove" are different writes whose
 * difference an admin cannot see in the cell afterwards.
 */

import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { FeePer, Locale } from "../../../../../src/api/generated/model";
import { mockApi, renderWithProviders, type MockApi } from "../../../../utils";
import {
  category,
  EUR_SETTINGS,
  Fees,
  feeRule,
  stubFees,
} from "../feesHarness";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
});

describe("FeeRuleGrid", () => {
  it("shows which rule a cell without its own falls through to", async () => {
    stubFees(api, {
      categories: [category(1, "Children")],
      rules: [feeRule(1, null), feeRule(null, null)],
    });
    renderWithProviders(<Fees />);

    expect(
      await screen.findByRole("button", {
        name: "Children, Reference: As Children, Every collection",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: "Every patron, Reference: As Every patron, Every collection",
      }),
    ).toBeInTheDocument();
  });

  it("shows a cell's own terms in the library currency", async () => {
    stubFees(api, { rules: [feeRule(null, null, 50)] });
    renderWithProviders(<Fees />);

    expect(
      await screen.findByRole("button", {
        name: /^Every patron, Every collection: .*0\.50.* a day/,
      }),
    ).toBeInTheDocument();
  });

  it("words every term a rule carries, a single free day apart from several", async () => {
    stubFees(api, {
      rules: [
        {
          ...feeRule(null, null, 200),
          per: FeePer.week,
          grace_days: 3,
          cap_minor: 1000,
          skip_closed_days: true,
        },
        { ...feeRule(null, 2, 50), grace_days: 1 },
      ],
    });
    renderWithProviders(<Fees />);

    expect(
      await screen.findByRole("button", {
        name: /^Every patron, Every collection: .*2\.00.* a week, first 3 days free, at most .*10\.00.*, closed days not counted$/,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: /^Every patron, Reference: .*0\.50.* a day, first day free$/,
      }),
    ).toBeInTheDocument();
  });

  it("says nothing is charged where no rule reaches a cell", async () => {
    stubFees(api);
    renderWithProviders(<Fees />);

    expect(
      await screen.findByRole("button", {
        name: "Every patron, Reference: Nothing charged",
      }),
    ).toBeInTheDocument();
  });

  it("makes a cell free with an empty amount rather than removing its rule", async () => {
    stubFees(api, { categories: [category(1, "Children")] });
    api.on("/api/fees/rules/1/2", { body: feeRule(1, 2, null) }, "PUT");
    renderWithProviders(<Fees />);

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Children, Reference: Nothing charged",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Make free" }));

    await waitFor(() =>
      expect(api.lastCall("/api/fees/rules/1/2", "PUT")?.body).toEqual({
        amount_minor: null,
      }),
    );
  });

  it("names the free button apart from an empty cell in German", async () => {
    stubFees(api, { categories: [category(1, "Children")] });
    renderWithProviders(<Fees />, { locale: Locale.de });

    fireEvent.click(
      await screen.findByRole("button", {
        name: /^Children, Reference: Keine Gebühr$/,
      }),
    );

    expect(
      screen.getByRole("button", { name: "Gebührenfrei machen" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Keine Gebühr" }),
    ).not.toBeInTheDocument();
  });

  it("removes a cell's own rule by its default path sides", async () => {
    stubFees(api, { rules: [feeRule(null, null)] });
    api.on("/api/fees/rules/default/default", { status: 204 }, "DELETE");
    renderWithProviders(<Fees />);

    fireEvent.click(
      await screen.findByRole("button", {
        name: /^Every patron, Every collection: /,
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));

    await waitFor(() =>
      expect(
        api.lastCall("/api/fees/rules/default/default", "DELETE"),
      ).toBeDefined(),
    );
  });

  it("saves typed terms in minor units", async () => {
    stubFees(api);
    api.on("/api/fees/rules/default/2", { body: feeRule(null, 2) }, "PUT");
    renderWithProviders(<Fees />);

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Every patron, Reference: Nothing charged",
      }),
    );
    fireEvent.change(screen.getByLabelText(/^Amount in EUR/), {
      target: { value: "0.25" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save rule" }));

    await waitFor(() =>
      expect(api.lastCall("/api/fees/rules/default/2", "PUT")?.body).toEqual({
        amount_minor: 25,
        per: "day",
        grace_days: 0,
        cap_minor: null,
        skip_closed_days: false,
      }),
    );
  });

  it("refuses an amount with too many decimals without asking the server", async () => {
    stubFees(api);
    renderWithProviders(<Fees />);

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Every patron, Reference: Nothing charged",
      }),
    );
    fireEvent.change(screen.getByLabelText(/^Amount in EUR/), {
      target: { value: "0.255" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save rule" }));

    expect(
      await screen.findByText(/The amount cannot be read/),
    ).toBeInTheDocument();
    expect(api.calls.filter((call) => call.method === "PUT")).toEqual([]);
  });

  it("asks for a currency before drawing any rule", async () => {
    stubFees(api, {
      settings: {
        ...EUR_SETTINGS,
        enabled: false,
        in_force: false,
        currency: null,
        currency_exponent: null,
      },
    });
    renderWithProviders(<Fees />);

    expect(
      await screen.findByText("Save a currency before setting a rule."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Rules" }),
    ).not.toBeInTheDocument();
  });

  it("lists a replaced rule in the history and not in its cell", async () => {
    stubFees(api, {
      rules: [
        {
          ...feeRule(null, null, 20),
          id: 1,
          superseded_at: "2026-11-05T00:00:00Z",
        },
        feeRule(null, null, 50),
      ],
    });
    renderWithProviders(<Fees />);

    expect(
      await screen.findByText(
        /^Every patron, Every collection: .*0\.20.* a day\. In force from/,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: /^Every patron, Every collection: .*0\.50.* a day$/,
      }),
    ).toBeInTheDocument();
  });
});
