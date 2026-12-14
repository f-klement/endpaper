/**
 * Tests for src/pages/components/PaidByOthers.tsx: a payment another person
 * brought to the desk, by its day and amount, and the payer only where they
 * agreed to be named (Q161).
 */

import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Locale } from "../../../src/api/generated/model";
import { PaidByOthers } from "../../../src/pages/components";
import { numericDate } from "../../../src/lib/date";
import { renderWithProviders } from "../../utils";

const PAID = {
  currency: "EUR",
  currency_exponent: 2,
  amount_minor: 450,
  paid_at: "2026-12-01T10:00:00Z",
  payer_name: null,
};

describe("PaidByOthers", () => {
  it("tells the day and the amount and names nobody where the payer did not ask", () => {
    renderWithProviders(<PaidByOthers payments={[PAID]} />);

    expect(
      screen.getByText(
        `${numericDate(PAID.paid_at, Locale.en)}: EUR 4.50 paid at the desk by another person`,
      ),
    ).toBeInTheDocument();
  });

  it("names a payer who asked to be named", () => {
    renderWithProviders(
      <PaidByOthers payments={[{ ...PAID, payer_name: "Grace Hopper" }]} />,
    );

    expect(
      screen.getByText(/EUR 4\.50 paid at the desk by Grace Hopper$/),
    ).toBeInTheDocument();
  });

  it("gives a currency without decimals no fraction", () => {
    renderWithProviders(
      <PaidByOthers
        payments={[{ ...PAID, currency: "JPY", currency_exponent: 0 }]}
      />,
    );

    expect(screen.getByText(/: JPY\s450 paid at the desk/)).toBeInTheDocument();
  });

  it("gives a currency three decimals where the server says so, whatever the browser's table holds", () => {
    // CLDR gives IQD no decimals and ISO 4217 three: the browser alone would
    // tell the patron a thousand times the amount.
    renderWithProviders(
      <PaidByOthers
        payments={[
          {
            ...PAID,
            currency: "IQD",
            currency_exponent: 3,
            amount_minor: 4500,
          },
        ]}
      />,
    );

    expect(
      screen.getByText(/: IQD\s4\.500 paid at the desk/),
    ).toBeInTheDocument();
  });

  it("says it in German", () => {
    renderWithProviders(<PaidByOthers payments={[PAID]} />, {
      locale: Locale.de,
    });

    expect(
      screen.getByText(/von einer anderen Person an der Theke bezahlt$/),
    ).toBeInTheDocument();
  });
});
