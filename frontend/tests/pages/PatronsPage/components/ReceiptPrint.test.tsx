/** Tests for src/pages/PatronsPage/components/ReceiptPrint.tsx. */

import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  FeeKind,
  Locale,
  PaymentMethod,
  type ReceiptOut,
} from "../../../../src/api/generated/model";
import { numericDate } from "../../../../src/lib/date";
import ReceiptPrint from "../../../../src/pages/PatronsPage/components/ReceiptPrint";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
  api.on("/api/library/profile", {
    body: { name: "Stadtbücherei Wien", opening_hours: null },
  });
});

const RECEIPT: ReceiptOut = {
  id: 12,
  patron_id: 7,
  patron_name: "Ada Lovelace",
  card_number: "A-1001",
  currency: "EUR",
  total_minor: 250,
  method: PaymentMethod.card,
  taken_at: "2026-11-21T10:00:00Z",
  taken_by: "desk",
  at_station: false,
  voided_at: null,
  voided_by: null,
  void_reason: null,
  lines: [
    {
      fee_id: 31,
      amount_minor: 250,
      fee: {
        id: 31,
        kind: FeeKind.overdue,
        currency: "EUR",
        amount_minor: 250,
        paid_minor: 250,
        forgiven_minor: 0,
        owed_minor: 0,
        late_days: 7,
        charged_days: 5,
        reason: null,
        charged_at: "2026-11-20T10:00:00Z",
        loan: { withheld: false, book_id: 42, title: "Dune" },
      },
    },
  ],
};

/** The part of the dialog that reaches paper. */
function printed(): HTMLElement {
  const receipt = document.querySelector<HTMLElement>("[data-print-alone]");
  if (receipt === null) throw new Error("nothing is marked for print");
  return receipt;
}

describe("ReceiptPrint", () => {
  it("prints the library, the number, the patron, each fee and the total", async () => {
    renderWithProviders(
      <ReceiptPrint
        receipt={RECEIPT}
        exponent={2}
        onClose={vi.fn<() => void>()}
      />,
    );

    await waitFor(() =>
      expect(printed()).toHaveTextContent("Stadtbücherei Wien"),
    );
    expect(printed()).toHaveTextContent("Receipt No. 12");
    expect(printed()).toHaveTextContent("Ada Lovelace, card A-1001");
    expect(printed()).toHaveTextContent("Late return of Dune");
    expect(printed()).toHaveTextContent("Days late: 7, charged: 5");
    expect(printed()).toHaveTextContent(/Total\s*EUR\s2\.50/);
    expect(printed()).toHaveTextContent("Paid by: Card");
  });

  it("leaves the patron line out where the server sent no name", () => {
    renderWithProviders(
      <ReceiptPrint
        receipt={{ ...RECEIPT, patron_name: null, card_number: null }}
        exponent={2}
        onClose={vi.fn<() => void>()}
      />,
    );

    expect(printed()).not.toHaveTextContent("Ada Lovelace");
    expect(printed()).not.toHaveTextContent("A-1001");
  });

  it("keeps the print button off the paper", () => {
    renderWithProviders(
      <ReceiptPrint
        receipt={RECEIPT}
        exponent={2}
        onClose={vi.fn<() => void>()}
      />,
    );

    expect(printed()).not.toContainElement(
      screen.getByRole("button", { name: "Print" }),
    );
  });

  it("names a title withheld from the reader as not shown here, not to you", () => {
    const line = RECEIPT.lines[0]!;
    renderWithProviders(
      <ReceiptPrint
        receipt={{
          ...RECEIPT,
          lines: [
            {
              ...line,
              fee: {
                ...line.fee,
                loan: { withheld: true, book_id: null, title: null },
              },
            },
          ],
        }}
        exponent={2}
        onClose={vi.fn<() => void>()}
      />,
    );

    expect(printed()).toHaveTextContent("Late return of a copy not shown here");
  });

  it("dates a void and names nobody who voided it", () => {
    renderWithProviders(
      <ReceiptPrint
        receipt={{
          ...RECEIPT,
          voided_at: "2026-11-22T10:00:00Z",
          voided_by: "Grace",
        }}
        exponent={2}
        onClose={vi.fn<() => void>()}
      />,
    );

    expect(printed()).toHaveTextContent(/Voided on \S+/);
    expect(printed()).not.toHaveTextContent("Grace");
  });
});

describe("ReceiptPrint, the day a late loan ended", () => {
  const ENDED = "2026-11-19T10:00:00Z";

  it("prints the day a loan came back", () => {
    printReceipt(withLoan({ returned_at: ENDED }));

    expect(printed()).toHaveTextContent(
      `returned ${numericDate(ENDED, Locale.en)}`,
    );
  });

  it("prints a loan declared lost as lost that day, never as returned", () => {
    printReceipt(withLoan({ returned_at: ENDED, lost_at: ENDED }));

    expect(printed()).toHaveTextContent(
      `lost ${numericDate(ENDED, Locale.en)}`,
    );
    expect(printed()).not.toHaveTextContent(/returned \d/);
  });

  it("prints no end on a loan still out", () => {
    printReceipt(withLoan({ returned_at: null }));

    expect(printed()).not.toHaveTextContent(/returned \d|lost \d/);
  });
});

function withLoan(loan: Record<string, unknown>): ReceiptOut {
  const line = RECEIPT.lines[0]!;
  return {
    ...RECEIPT,
    lines: [
      {
        ...line,
        fee: { ...line.fee, loan: { ...line.fee.loan!, ...loan } },
      },
    ],
  };
}

function printReceipt(receipt: ReceiptOut) {
  renderWithProviders(
    <ReceiptPrint
      receipt={receipt}
      exponent={2}
      onClose={vi.fn<() => void>()}
    />,
  );
}
