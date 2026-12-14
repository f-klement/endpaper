/** Tests for src/pages/PatronsPage/components/PayForAnother.tsx: paying for another patron at the desk. */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  type PayForAnotherOut,
  type ReceiptForAnotherOut,
} from "../../../../src/api/generated/model";
import PayForAnother from "../../../../src/pages/PatronsPage/components/PayForAnother";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const VIEW = "/api/patrons/7/pay-for-another";

let api: MockApi;

const OWING: PayForAnotherOut = {
  currency: "EUR",
  currency_exponent: 2,
  owed_minor: 450,
  late_items: 2,
};

const RECEIPT: ReceiptForAnotherOut = {
  id: 40,
  payee: "Lovelace, A.",
  library: "Town Library",
  currency: "EUR",
  currency_exponent: 2,
  total_minor: 200,
  taken_at: "2026-12-01T10:00:00Z",
  payer_name: null,
};

beforeEach(() => {
  api = mockApi();
  api.on(VIEW, { body: OWING }, "GET");
  api.on(VIEW, { status: 201, body: RECEIPT }, "POST");
});

function open(onBack = () => {}) {
  renderWithProviders(<PayForAnother patronId={7} onBack={onBack} />);
}

const posts = () => api.calls.filter((call) => call.method === "POST");

async function payTyped(amount: string) {
  const user = userEvent.setup();
  const field = await screen.findByLabelText("Amount (EUR)");
  await user.clear(field);
  await user.type(field, amount);
  return user;
}

describe("PayForAnother", () => {
  it("tells the total and the late items, reading the pay view alone", async () => {
    open();

    expect(await screen.findByText("Owed: EUR 4.50")).toBeInTheDocument();
    expect(screen.getByText("Late items: 2")).toBeInTheDocument();
    expect(api.calls.map((call) => call.url)).toEqual([
      expect.stringContaining(VIEW),
    ]);
  });

  it("takes a part of the total, oldest fees first, naming nobody", async () => {
    open();
    const user = await payTyped("2.00");

    await user.click(screen.getByRole("button", { name: "Pay" }));

    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]!.body).toEqual({
      total_minor: 200,
      method: "cash",
      request_key: expect.stringMatching(/^[0-9a-f-]{36}$/),
      payer_name: null,
    });
  });

  it("refuses more than is owed and sends nothing", async () => {
    open();
    const user = await payTyped("5.00");

    await user.click(screen.getByRole("button", { name: "Pay" }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "That is more than is owed.",
    );
    expect(posts()).toHaveLength(0);
  });

  it("asks for the name of a payer who asked to be named before sending", async () => {
    open();
    const user = await payTyped("4.50");
    await user.click(
      screen.getByRole("checkbox", {
        name: "The person paying asks to be named",
      }),
    );

    await user.click(screen.getByRole("button", { name: "Pay" }));
    expect(screen.getByRole("alert")).toHaveTextContent("A name is needed");
    expect(posts()).toHaveLength(0);

    await user.type(
      screen.getByLabelText("Name of the person paying"),
      " Grace Hopper ",
    );
    await user.click(screen.getByRole("button", { name: "Pay" }));
    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]!.body).toMatchObject({
      total_minor: 450,
      payer_name: "Grace Hopper",
    });
  });

  it("names nobody when the box was ticked, a name typed, and the box unticked", async () => {
    open();
    const user = await payTyped("2.00");
    const tick = screen.getByRole("checkbox", {
      name: "The person paying asks to be named",
    });
    await user.click(tick);
    await user.type(
      screen.getByLabelText("Name of the person paying"),
      "Grace Hopper",
    );
    await user.click(tick);

    await user.click(screen.getByRole("button", { name: "Pay" }));

    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]!.body).toMatchObject({ payer_name: null });
  });

  it("reads and sends a currency without decimals in whole units", async () => {
    api.on(
      VIEW,
      {
        body: {
          ...OWING,
          currency: "JPY",
          currency_exponent: 0,
          owed_minor: 500,
        },
      },
      "GET",
    );
    open();
    const user = userEvent.setup();
    const field = await screen.findByLabelText("Amount (JPY)");
    expect(field).toHaveValue("500");
    await user.clear(field);
    await user.type(field, "300");

    await user.click(screen.getByRole("button", { name: "Pay" }));

    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]!.body).toMatchObject({ total_minor: 300 });
  });

  it("prints no payer line on the receipt of a payer who was not named", async () => {
    open();
    const user = await payTyped("2.00");

    await user.click(screen.getByRole("button", { name: "Pay" }));

    const number = await screen.findByText("Receipt No. 40");
    const paper = number.closest("[data-print-alone]") as HTMLElement;
    expect(within(paper).queryByText(/^From\b/)).toBeNull();
  });

  it("prints the payer a receipt with the patron's surname and initial and no card", async () => {
    api.on(
      VIEW,
      { status: 201, body: { ...RECEIPT, payer_name: "Grace Hopper" } },
      "POST",
    );
    open();
    const user = await payTyped("2.00");

    await user.click(screen.getByRole("button", { name: "Pay" }));

    const number = await screen.findByText("Receipt No. 40");
    const paper = number.closest("[data-print-alone]") as HTMLElement;
    expect(within(paper).getByText("Town Library")).toBeInTheDocument();
    expect(
      within(paper).getByText("Paid for Lovelace, A."),
    ).toBeInTheDocument();
    expect(within(paper).getByText("From Grace Hopper")).toBeInTheDocument();
    expect(within(paper).getByText("EUR 2.00")).toBeInTheDocument();
    expect(within(paper).queryByText(/card/i)).toBeNull();
  });

  it("words the server's refusal of an overpayment", async () => {
    api.on(
      VIEW,
      {
        status: 400,
        body: {
          detail: { code: "overpaid", message: "That is more than is owed." },
        },
      },
      "POST",
    );
    open();
    const user = await payTyped("4.50");

    await user.click(screen.getByRole("button", { name: "Pay" }));

    expect(
      await screen.findByText("That is more than is owed."),
    ).toBeInTheDocument();
  });

  it("offers no payment while nothing is owed, only the way back", async () => {
    api.on(VIEW, { body: { ...OWING, owed_minor: 0, late_items: 0 } }, "GET");
    const back = vi.fn<() => void>();
    open(back);

    expect(await screen.findByText("Nothing owed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pay" })).toBeNull();
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Back to the record" }));
    expect(back).toHaveBeenCalledOnce();
  });
});
