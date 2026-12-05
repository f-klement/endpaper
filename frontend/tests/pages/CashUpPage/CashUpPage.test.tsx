/** Tests for src/pages/CashUpPage: one day's receipts taken and voided, and the totals per till. */

import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import {
  PaymentMethod,
  Till,
  type StatisticsCashUpOut,
} from "../../../src/api/generated/model";
import CashUpPage from "../../../src/pages/CashUpPage";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

const CASH_UP = "/api/statistics/cash-up";

let api: MockApi;

function cashUp(rest: Partial<StatisticsCashUpOut> = {}): StatisticsCashUpOut {
  return {
    day: "2026-11-18",
    currency: "EUR",
    currency_exponent: 2,
    taken: [
      {
        receipt: 41,
        taken_at: "2026-11-18T10:00:00Z",
        method: PaymentMethod.card,
        total_minor: 300,
        till: Till.station,
        voided_at: null,
      },
    ],
    voided: [],
    totals: [
      {
        till: Till.desk,
        method: PaymentMethod.cash,
        taken_minor: 500,
        voided_minor: 200,
        refunded_minor: 0,
      },
    ],
    refunded: [],
    refunds_voided: [],
    ...rest,
  };
}

beforeEach(() => {
  api = mockApi();
  api.on(CASH_UP, { body: cashUp() });
});

describe("CashUpPage", () => {
  it("lists a receipt taken by its number, method and till", async () => {
    renderWithProviders(<CashUpPage />);
    const taken = (await screen.findByText("Receipts taken")).closest(
      "section",
    );
    expect(taken).toHaveTextContent("41");
    expect(taken).toHaveTextContent("Card");
    expect(taken).toHaveTextContent("Station");
    expect(taken).toHaveTextContent("EUR 3.00");
  });

  it("says no receipt was voided on a day with none", async () => {
    renderWithProviders(<CashUpPage />);
    const voided = (await screen.findByText("Receipts voided")).closest(
      "section",
    );
    expect(voided).toHaveTextContent("None.");
  });

  it("lists a refund given that day by its number, method and till", async () => {
    api.on(CASH_UP, {
      body: cashUp({
        refunded: [
          {
            refund: 7,
            given_at: "2026-11-18T11:00:00Z",
            method: PaymentMethod.cash,
            amount_minor: 450,
            till: Till.desk,
            voided_at: null,
          },
        ],
      }),
    });
    renderWithProviders(<CashUpPage />);
    const refunded = (await screen.findByText("Refunds given")).closest(
      "section",
    );
    expect(refunded).toHaveTextContent("7");
    expect(refunded).toHaveTextContent("Cash");
    expect(refunded).toHaveTextContent("EUR 4.50");
  });

  it("takes a till's refunds out of its net", async () => {
    api.on(CASH_UP, {
      body: cashUp({
        totals: [
          {
            till: Till.desk,
            method: PaymentMethod.cash,
            taken_minor: 500,
            voided_minor: 200,
            refunded_minor: 50,
          },
        ],
      }),
    });
    renderWithProviders(<CashUpPage />);
    const totals = (await screen.findByText("Totals by till")).closest(
      "section",
    );
    expect(totals).toHaveTextContent("EUR 2.50");
  });

  it("nets each till's takings against its voids", async () => {
    renderWithProviders(<CashUpPage />);
    const totals = (await screen.findByText("Totals by till")).closest(
      "section",
    );
    expect(totals).toHaveTextContent("Desk");
    expect(totals).toHaveTextContent("EUR 5.00");
    expect(totals).toHaveTextContent("EUR 2.00");
    expect(totals).toHaveTextContent("EUR 3.00");
  });

  it("asks for today until a day is chosen, then for that day", async () => {
    renderWithProviders(<CashUpPage />);
    await screen.findByText("Receipts taken");
    expect(api.lastCall(CASH_UP)?.url).not.toContain("day=");
    fireEvent.change(screen.getByLabelText("Day"), {
      target: { value: "2026-11-17" },
    });
    await waitFor(() =>
      expect(api.lastCall(CASH_UP)?.url).toContain("day=2026-11-17"),
    );
  });

  it("draws no sheet where no currency is chosen", async () => {
    api.on(CASH_UP, {
      body: cashUp({ currency: null, currency_exponent: null }),
    });
    renderWithProviders(<CashUpPage />);
    expect(
      await screen.findByText("No currency is chosen, so no fee is taken."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Receipts taken")).toBeNull();
  });
});
