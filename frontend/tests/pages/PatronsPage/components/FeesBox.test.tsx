/** Tests for src/pages/PatronsPage/components/FeesBox.tsx. */

import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { getGetPatronFeesQueryKey } from "../../../../src/api/generated/endpoints/fees/fees";
import {
  FeeKind,
  Locale,
  PaymentMethod,
  type FeeOut,
  type PatronFeesOut,
  type PatronOut,
  type ReceiptOut,
  type RefundOut,
} from "../../../../src/api/generated/model";
import FeesBox from "../../../../src/pages/PatronsPage/components/FeesBox";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

let api: MockApi;

const PATRON: PatronOut = {
  id: 7,
  card_number: "A-1001",
  surname: "Lovelace",
  given_names: "Ada",
  enrolled_at: "2026-01-01T12:00:00Z",
};

const FEE: FeeOut = {
  id: 31,
  kind: FeeKind.overdue,
  currency: "EUR",
  amount_minor: 250,
  paid_minor: 0,
  forgiven_minor: 0,
  owed_minor: 250,
  late_days: 7,
  charged_days: 5,
  reason: null,
  charged_at: "2026-11-20T10:00:00Z",
  loan: {
    withheld: false,
    book_id: 42,
    title: "Dune",
    loaned_at: "2026-10-01T10:00:00Z",
    due_at: "2026-11-13T10:00:00Z",
    returned_at: "2026-11-20T10:00:00Z",
  },
};

const RECEIPT: ReceiptOut = {
  id: 12,
  patron_id: 7,
  patron_name: "Ada Lovelace",
  card_number: "A-1001",
  currency: "EUR",
  total_minor: 250,
  method: PaymentMethod.cash,
  taken_at: "2026-11-21T10:00:00Z",
  taken_by: "desk",
  at_station: false,
  voided_at: null,
  voided_by: null,
  void_reason: null,
  lines: [{ fee_id: 31, amount_minor: 250, fee: FEE }],
};

/** A found copy's replacement, paid in full, all of it due back. */
const FOUND: FeeOut = {
  ...FEE,
  id: 33,
  kind: FeeKind.replacement,
  amount_minor: 1000,
  paid_minor: 1000,
  owed_minor: 0,
  late_days: null,
  charged_days: null,
  found_at: "2026-11-25T10:00:00Z",
  refund_due_minor: 1000,
};

const REFUND: RefundOut = {
  id: 5,
  patron_id: 7,
  fee_id: 33,
  currency: "EUR",
  amount_minor: 1000,
  method: PaymentMethod.cash,
  given_at: "2026-11-26T10:00:00Z",
  given_by: "desk",
  at_station: false,
  voided_at: null,
  voided_by: null,
  void_reason: null,
};

const REFUNDS = "/api/patrons/7/refunds";

function ledger(overrides: Partial<PatronFeesOut> = {}): PatronFeesOut {
  return {
    currency: "EUR",
    currency_exponent: 2,
    owed_minor: 250,
    fees: [FEE],
    receipts: [],
    refunds: [],
    ...overrides,
  };
}

const BILL = "/api/patrons/7/fees";
const PAYMENTS = "/api/patrons/7/payments";

const posts = (path: string) =>
  api.calls.filter((call) => call.url.includes(path) && call.method === "POST");

beforeEach(() => {
  api = mockApi();
  api.on(BILL, { body: ledger() }, "GET");
  api.on("/api/library/profile", {
    body: { name: "Stadtbücherei", opening_hours: null },
  });
});

/** Render the box and open it, waiting for the bill. */
async function openBox(mayJudge = true, locale: Locale = Locale.en) {
  renderWithProviders(<FeesBox patron={PATRON} mayJudge={mayJudge} />, {
    locale,
  });
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: /fees|gebühren/i }));
  await screen.findByText(/^Owed|^Offen/);
  return user;
}

describe("FeesBox", () => {
  it("reads no bill until it is opened", () => {
    renderWithProviders(<FeesBox patron={PATRON} mayJudge />);

    expect(api.calls.filter((call) => call.url.includes(BILL))).toEqual([]);
  });

  it("shows the balance and each open fee with what it was for", async () => {
    await openBox();

    expect(screen.getByText("Owed: EUR 2.50")).toBeInTheDocument();
    expect(screen.getByText("Late return of Dune")).toBeInTheDocument();
  });

  it("names the yearly card fee", async () => {
    api.on(
      BILL,
      {
        body: ledger({
          fees: [{ ...FEE, kind: FeeKind.card_fee, loan: null }],
        }),
      },
      "GET",
    );
    await openBox();

    expect(screen.getByText("Yearly card fee")).toBeInTheDocument();
  });

  it("names a title the reader may not see as not shown", async () => {
    api.on(
      BILL,
      {
        body: ledger({
          fees: [{ ...FEE, loan: { withheld: true, title: null } }],
        }),
      },
      "GET",
    );
    await openBox();

    expect(
      screen.getByText("Late return of a copy not shown to you"),
    ).toBeInTheDocument();
  });

  it("formats an amount by the currency's own exponent", async () => {
    api.on(
      BILL,
      {
        body: ledger({
          currency: "KWD",
          currency_exponent: 3,
          owed_minor: 1500,
          fees: [
            { ...FEE, currency: "KWD", amount_minor: 1500, owed_minor: 1500 },
          ],
        }),
      },
      "GET",
    );
    await openBox();

    expect(screen.getByText("Owed: KWD 1.500")).toBeInTheDocument();
  });

  it("sends nothing when the payment is cancelled", async () => {
    const user = await openBox();

    await user.click(screen.getByRole("button", { name: "Take payment" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(posts(PAYMENTS)).toEqual([]);
  });

  it("sends one request with its key when Pay is submitted twice in one tick", async () => {
    api.on(PAYMENTS, { status: 201, body: RECEIPT }, "POST");
    const user = await openBox();

    await user.click(screen.getByRole("button", { name: "Take payment" }));
    const form = screen.getByRole("button", { name: "Pay" }).closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);

    await screen.findByText("Receipt No. 12");
    expect(posts(PAYMENTS)).toHaveLength(1);
    expect(posts(PAYMENTS)[0]!.body).toEqual({
      total_minor: 250,
      method: PaymentMethod.cash,
      request_key: expect.stringMatching(
        /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
      ),
    });
  });

  it("shows the receipt and reads the bill again when cancelled while paying", async () => {
    let answer!: (stub: { status: number; body: ReceiptOut }) => void;
    api.on(
      PAYMENTS,
      () =>
        new Promise((resolve) => {
          answer = resolve;
        }),
      "POST",
    );
    const user = await openBox();
    const bills = () =>
      api.calls.filter((call) => call.url.includes(BILL)).length;
    const before = bills();

    await user.click(screen.getByRole("button", { name: "Take payment" }));
    await user.click(screen.getByRole("button", { name: "Pay" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    answer({ status: 201, body: RECEIPT });

    expect(await screen.findByText("Receipt No. 12")).toBeInTheDocument();
    await waitFor(() => expect(bills()).toBe(before + 1));
  });

  it("keeps the receipt open when reading the bill again fails", async () => {
    api.on(PAYMENTS, { status: 201, body: RECEIPT }, "POST");
    const { queryClient } = renderWithProviders(
      <FeesBox patron={PATRON} mayJudge />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /fees/i }));
    await screen.findByText(/^Owed/);
    api.on(BILL, { status: 500, body: { detail: "Down" } }, "GET");

    await user.click(screen.getByRole("button", { name: "Take payment" }));
    await user.click(screen.getByRole("button", { name: "Pay" }));
    await screen.findByText("Receipt No. 12");
    // The failed read has landed once the bill's own query holds its error;
    // the zero delay turn after it lets the observers hear of it, as they hear
    // on a timer.
    await waitFor(() =>
      expect(
        queryClient.getQueryState(getGetPatronFeesQueryKey(PATRON.id))?.status,
      ).toBe("error"),
    );
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));

    expect(screen.getByText("Receipt No. 12")).toBeInTheDocument();
  });

  it("resends the same key on a retry after a failure", async () => {
    api.on(PAYMENTS, { status: 409, body: { detail: "Down" } }, "POST");
    const user = await openBox();

    await user.click(screen.getByRole("button", { name: "Take payment" }));
    await user.click(screen.getByRole("button", { name: "Pay" }));
    await screen.findByText("Down");
    api.on(PAYMENTS, { status: 201, body: RECEIPT }, "POST");
    await user.click(screen.getByRole("button", { name: "Pay" }));

    await screen.findByText("Receipt No. 12");
    const keys = posts(PAYMENTS).map(
      (call) => (call.body as { request_key: string }).request_key,
    );
    expect(keys).toHaveLength(2);
    expect(keys[1]).toBe(keys[0]);
  });

  it("gives each payment dialog a key of its own", async () => {
    api.on(PAYMENTS, { status: 201, body: RECEIPT }, "POST");
    const user = await openBox();

    const payOnce = async () => {
      await user.click(screen.getByRole("button", { name: "Take payment" }));
      await user.click(screen.getByRole("button", { name: "Pay" }));
      await screen.findByText("Receipt No. 12");
      await user.click(screen.getByRole("button", { name: "Close" }));
    };
    await payOnce();
    await payOnce();

    const keys = posts(PAYMENTS).map(
      (call) => (call.body as { request_key: string }).request_key,
    );
    expect(new Set(keys).size).toBe(2);
  });

  it("sends nothing for an amount more precise than the currency", async () => {
    const user = await openBox();

    await user.click(screen.getByRole("button", { name: "Take payment" }));
    const amount = screen.getByRole("textbox", { name: "Amount (EUR)" });
    await user.clear(amount);
    await user.type(amount, "1.005");
    await user.click(screen.getByRole("button", { name: "Pay" }));

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(posts(PAYMENTS)).toEqual([]);
  });

  it("offers a station payment but no waiver, hand charge or void", async () => {
    api.on(BILL, { body: ledger({ receipts: [RECEIPT] }) }, "GET");
    await openBox(false);

    expect(
      screen.getByRole("button", { name: "Take payment" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Print" })).toBeInTheDocument();
    for (const name of ["Waive", "Add a charge", "Void"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("waives a fee with its reason, all that is left when no amount is typed", async () => {
    api.on("/api/fees/31/waive", { body: { ...FEE, owed_minor: 0 } }, "POST");
    const user = await openBox();

    await user.click(screen.getByRole("button", { name: "Waive" }));
    const dialog = screen.getByRole("dialog");
    await user.type(
      within(dialog).getByRole("textbox", { name: "Reason" }),
      "Ill",
    );
    await user.click(within(dialog).getByRole("button", { name: "Waive" }));

    await waitFor(() => expect(posts("/api/fees/31/waive")).toHaveLength(1));
    expect(posts("/api/fees/31/waive")[0]!.body).toEqual({
      amount_minor: null,
      reason: "Ill",
    });
  });

  it("refuses to send a judgement without a reason", async () => {
    const user = await openBox();

    await user.click(screen.getByRole("button", { name: "Add a charge" }));
    const dialog = screen.getByRole("dialog");
    await user.type(
      within(dialog).getByRole("textbox", { name: "Amount (EUR)" }),
      "3",
    );

    expect(
      within(dialog).getByRole("button", { name: "Add a charge" }),
    ).toBeDisabled();
  });

  it("adds one charge when Add a charge is submitted twice in one tick", async () => {
    api.on("/api/patrons/7/charges", { status: 201, body: FEE }, "POST");
    const user = await openBox();

    await user.click(screen.getByRole("button", { name: "Add a charge" }));
    const dialog = screen.getByRole("dialog");
    await user.type(
      within(dialog).getByRole("textbox", { name: "Amount (EUR)" }),
      "3",
    );
    await user.type(
      within(dialog).getByRole("textbox", { name: "Reason" }),
      "Lost card",
    );
    const form = within(dialog)
      .getByRole("button", { name: "Add a charge" })
      .closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(posts("/charges")).toHaveLength(1);
  });

  it("voids a receipt with its reason", async () => {
    api.on(BILL, { body: ledger({ receipts: [RECEIPT] }) }, "GET");
    api.on(
      "/api/receipts/12/void",
      { body: { ...RECEIPT, voided_at: "2026-11-22T10:00:00Z" } },
      "POST",
    );
    const user = await openBox();

    await user.click(screen.getByRole("button", { name: "Void" }));
    const dialog = screen.getByRole("dialog");
    await user.type(
      within(dialog).getByRole("textbox", { name: "Reason" }),
      "Wrong patron",
    );
    await user.click(within(dialog).getByRole("button", { name: "Void" }));

    await waitFor(() => expect(posts("/api/receipts/12/void")).toHaveLength(1));
    expect(posts("/api/receipts/12/void")[0]!.body).toEqual({
      reason: "Wrong patron",
    });
  });

  it("words a refusal by its code in the reader's language", async () => {
    api.on(
      PAYMENTS,
      {
        status: 400,
        body: {
          detail: { message: "That is more than is owed.", code: "overpaid" },
        },
      },
      "POST",
    );
    const user = await openBox(true, Locale.de);

    await user.click(screen.getByRole("button", { name: "Zahlung annehmen" }));
    await user.click(screen.getByRole("button", { name: "Bezahlen" }));

    expect(
      await screen.findByText("Das ist mehr, als offen ist."),
    ).toBeInTheDocument();
  });

  it("words a payment refused for mixed currencies in the reader's language", async () => {
    api.on(
      PAYMENTS,
      {
        status: 400,
        body: {
          detail: {
            message: "These fees are in more than one currency.",
            code: "mixed_currencies",
          },
        },
      },
      "POST",
    );
    const user = await openBox(true, Locale.de);

    await user.click(screen.getByRole("button", { name: "Zahlung annehmen" }));
    await user.click(screen.getByRole("button", { name: "Bezahlen" }));

    expect(
      await screen.findByText(/^Diese Gebühren sind in mehr als einer Währung/),
    ).toBeInTheDocument();
  });

  it("gives back all that is due on a found copy's replacement, under the dialog's key", async () => {
    api.on(BILL, { body: ledger({ fees: [FEE, FOUND] }) }, "GET");
    api.on(REFUNDS, { status: 201, body: REFUND }, "POST");
    const user = await openBox();

    expect(screen.getByText("EUR 10.00 due back")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Give refund" }));
    const dialog = screen.getByRole("dialog");
    await user.click(
      within(dialog).getByRole("button", { name: "Give refund" }),
    );

    await waitFor(() => expect(posts(REFUNDS)).toHaveLength(1));
    expect(posts(REFUNDS)[0]!.body).toEqual({
      fee_id: 33,
      amount_minor: 1000,
      method: PaymentMethod.cash,
      request_key: expect.stringMatching(/^[0-9a-f-]{36}$/),
    });
  });

  it("gives one refund when Give refund is submitted twice in one tick", async () => {
    api.on(BILL, { body: ledger({ fees: [FEE, FOUND] }) }, "GET");
    api.on(REFUNDS, { status: 201, body: REFUND }, "POST");
    const user = await openBox();

    await user.click(screen.getByRole("button", { name: "Give refund" }));
    const form = within(screen.getByRole("dialog"))
      .getByRole("button", { name: "Give refund" })
      .closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(posts(REFUNDS)).toHaveLength(1);
  });

  it("refuses to send a refund above what is due back", async () => {
    api.on(BILL, { body: ledger({ fees: [FEE, FOUND] }) }, "GET");
    const user = await openBox();

    await user.click(screen.getByRole("button", { name: "Give refund" }));
    const dialog = screen.getByRole("dialog");
    const amount = within(dialog).getByRole("textbox", {
      name: "Amount (EUR)",
    });
    await user.clear(amount);
    await user.type(amount, "10.01");
    await user.click(
      within(dialog).getByRole("button", { name: "Give refund" }),
    );

    expect(within(dialog).getByRole("alert")).toHaveTextContent(
      "That is more than is due back.",
    );
    expect(posts(REFUNDS)).toEqual([]);
  });

  it("offers a station a refund but no refund's void", async () => {
    api.on(
      BILL,
      { body: ledger({ fees: [FEE, FOUND], refunds: [REFUND] }) },
      "GET",
    );
    await openBox(false);

    expect(
      screen.getByRole("button", { name: "Give refund" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Void" })).toBeNull();
  });

  it("voids a refund with its reason", async () => {
    api.on(BILL, { body: ledger({ refunds: [REFUND] }) }, "GET");
    api.on(
      "/api/refunds/5/void",
      { body: { ...REFUND, voided_at: "2026-11-27T10:00:00Z" } },
      "POST",
    );
    const user = await openBox();

    expect(
      screen.getByText("11/26/2026: EUR 10.00 given back, Cash"),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Void" }));
    const dialog = screen.getByRole("dialog");
    await user.type(
      within(dialog).getByRole("textbox", { name: "Reason" }),
      "Wrong fee",
    );
    await user.click(within(dialog).getByRole("button", { name: "Void" }));

    await waitFor(() => expect(posts("/api/refunds/5/void")).toHaveLength(1));
    expect(posts("/api/refunds/5/void")[0]!.body).toEqual({
      reason: "Wrong fee",
    });
  });

  it("words a receipt void refused for a refund in the reader's language", async () => {
    api.on(BILL, { body: ledger({ receipts: [RECEIPT] }) }, "GET");
    api.on(
      "/api/receipts/12/void",
      {
        status: 409,
        body: {
          detail: {
            message: "A refund gave back what this receipt paid.",
            code: "refunded",
          },
        },
      },
      "POST",
    );
    const user = await openBox(true, Locale.de);

    await user.click(screen.getByRole("button", { name: "Stornieren" }));
    const dialog = screen.getByRole("dialog");
    await user.type(
      within(dialog).getByRole("textbox", { name: "Grund" }),
      "x",
    );
    await user.click(
      within(dialog).getByRole("button", { name: "Stornieren" }),
    );

    expect(
      await screen.findByText(/^Eine Erstattung hat zurückgezahlt/),
    ).toBeInTheDocument();
  });
});
