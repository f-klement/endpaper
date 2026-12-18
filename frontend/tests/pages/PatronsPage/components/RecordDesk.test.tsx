/** Tests for src/pages/PatronsPage/components/RecordDesk.tsx: scanning on a patron's record, and the fee popup. */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import type {
  AccruedFeeOut,
  DeskCopyOut,
  RecordScanOut,
} from "../../../../src/api/generated/model";
import { Locale } from "../../../../src/api/generated/model";
import QrCode from "../../../../src/components/QrCode";
import { hourMinute } from "../../../../src/lib/date";
import RecordDesk from "../../../../src/pages/PatronsPage/components/RecordDesk";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const SCAN = "/api/loans/desk/patrons/7";
const PAYMENTS = "/api/patrons/7/payments";
const CODE = "E0001234";
const FIELD = "Scan a copy or a library card";
const FEE: AccruedFeeOut = {
  fee_id: 41,
  patron_id: 7,
  amount_minor: 250,
  owed_minor: 750,
  currency: "EUR",
};

let api: MockApi;

beforeEach(() => {
  api = mockApi();
});

function copy(overrides: Partial<DeskCopyOut> = {}): DeskCopyOut {
  return { book_id: 11, title: "Dune", is_out: false, ...overrides };
}

function answer(overrides: Partial<RecordScanOut> = {}): RecordScanOut {
  return { outcome: "returned", copies: [copy()], ...overrides };
}

function refused(code: string) {
  return { status: 409, body: { detail: { message: "No.", code } } };
}

function answers(body: RecordScanOut) {
  api.on(SCAN, { body }, "POST");
}

interface Opened {
  isAdmin?: boolean;
  onSwitch?: (patronId: number) => void;
}

function openDesk({ isAdmin = false, onSwitch = () => {} }: Opened = {}) {
  return renderWithProviders(
    <RecordDesk patronId={7} isAdmin={isAdmin} onSwitch={onSwitch} />,
  );
}

async function scan(code: string = CODE) {
  const user = userEvent.setup();
  await user.type(screen.getByRole("textbox", { name: FIELD }), code);
  await user.keyboard("{Enter}");
  return user;
}

function bodiesTo(path: string): unknown[] {
  const calls = api.calls.filter((call) => call.url.endsWith(path));
  return calls.map((call) => call.body);
}

async function thePopup() {
  return screen.findByRole("dialog", { name: "Fee charged" });
}

describe("RecordDesk", () => {
  it("sends the scanned code and says the copy was returned", async () => {
    answers(answer());
    openDesk();

    await scan();

    expect(await screen.findByText("Returned.")).toBeInTheDocument();
    expect(bodiesTo(SCAN)).toEqual([{ scanned: CODE }]);
  });

  it("says a copy on the shelf was lent", async () => {
    answers(answer({ outcome: "lent" }));
    openDesk();

    await scan();

    expect(await screen.findByText("Lent.")).toBeInTheDocument();
  });

  it("hands another card's holder to the caller and says nothing itself", async () => {
    answers(answer({ outcome: "switch", copies: [], patron_id: 8 }));
    const switched: number[] = [];
    openDesk({ onSwitch: (id) => switched.push(id) });

    await scan("C0004321");

    await waitFor(() => expect(switched).toEqual([8]));
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("sends the copy picked where the scan named several", async () => {
    const copies = [copy(), copy({ book_id: 12 })];
    answers(answer({ outcome: "choose", copies }));
    openDesk();
    const user = await scan();
    const picks = await screen.findAllByRole("button", { name: "This one" });

    await user.click(picks[1]!);

    const sent = [{ scanned: CODE }, { book_id: 12 }];
    await waitFor(() => expect(bodiesTo(SCAN)).toEqual(sent));
  });

  it("words a copy on loan to another patron and offers no way past it", async () => {
    api.on(SCAN, refused("lent_to_another"), "POST");
    openDesk({ isAdmin: true });

    await scan();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "This copy is on loan to another patron. Return it at the desk first.",
    );
    expect(within(alert).queryByRole("button")).toBeNull();
  });

  it("words a blocked card and offers an admin no way past it", async () => {
    api.on(SCAN, refused("patron_blocked"), "POST");
    openDesk({ isAdmin: true });

    await scan();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "This card is blocked from borrowing. The patron's record says why.",
    );
    expect(within(alert).queryByRole("button")).toBeNull();
  });

  it("lends past fees due by sending the scan again with that acknowledgement", async () => {
    api.on(SCAN, refused("fees_due"), "POST");
    openDesk();
    const user = await scan();
    answers(answer({ outcome: "lent" }));

    await user.click(
      await screen.findByRole("button", { name: "Lend it anyway" }),
    );

    expect(await screen.findByText("Lent.")).toBeInTheDocument();
    const resent = { scanned: CODE, acknowledge_fees_due: true };
    expect(bodiesTo(SCAN)[1]).toEqual(resent);
  });

  it("lets an admin lend a copy held for another, cancelling its pickup", async () => {
    api.on(SCAN, refused("held_for_another"), "POST");
    openDesk({ isAdmin: true });
    const user = await scan();
    answers(answer({ outcome: "lent", pickup_cancelled: true }));
    const past = "Lend it anyway and cancel the pickup";

    await user.click(await screen.findByRole("button", { name: past }));

    expect(
      await screen.findByText(/keeps its place in this title's queue/),
    ).toBeInTheDocument();
    const resent = { scanned: CODE, acknowledge_held_for_another: true };
    expect(bodiesTo(SCAN)[1]).toEqual(resent);
  });

  it("sends a member to an admin for a copy held for another, with no button", async () => {
    api.on(SCAN, refused("held_for_another"), "POST");
    openDesk();

    await scan();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "Ask an admin to lend a copy set aside for another reader.",
    );
    expect(within(alert).queryByRole("button")).toBeNull();
  });

  it.each<[string, boolean, string]>([
    ["not_lendable", false, "acknowledge_not_lendable"],
    ["damaged", false, "acknowledge_damaged"],
    ["loan_limit", true, "acknowledge_limit"],
  ])(
    "passes %s by sending the scan again with its own acknowledgement",
    async (code, isAdmin, flag) => {
      api.on(SCAN, refused(code), "POST");
      openDesk({ isAdmin });
      const user = await scan();
      answers(answer({ outcome: "lent" }));

      await user.click(
        await screen.findByRole("button", { name: "Lend it anyway" }),
      );

      expect(await screen.findByText("Lent.")).toBeInTheDocument();
      expect(bodiesTo(SCAN)[1]).toEqual({ scanned: CODE, [flag]: true });
    },
  );

  it("sends a member to an admin past the loan limit, with no button", async () => {
    api.on(SCAN, refused("loan_limit"), "POST");
    openDesk();

    await scan();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "Ask an admin to lend past the loan limit.",
    );
    expect(within(alert).queryByRole("button")).toBeNull();
  });

  it("sends a closed pickup's slip code as scanned and words the server's unknown", async () => {
    api.on(SCAN, { status: 404, body: { detail: "Not found" } }, "POST");
    openDesk();

    await scan("K7M2Q9R4");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Nothing on the shelf carries that code, or no patron carries that card.",
    );
    expect(bodiesTo(SCAN)).toEqual([{ scanned: "K7M2Q9R4" }]);
  });

  it("words a lost copy and offers no way past it", async () => {
    api.on(SCAN, refused("lost"), "POST");
    openDesk({ isAdmin: true });

    await scan();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "This copy is recorded as lost. Scan it back in at the desk, which finds it.",
    );
    expect(within(alert).queryByRole("button")).toBeNull();
  });
});

describe("The fee popup", () => {
  it("shows the fee a return charged and what is owed in all", async () => {
    answers(answer({ fee: FEE }));
    openDesk();

    await scan();

    expect(await thePopup()).toHaveTextContent(
      /This return charged EUR\s2\.50\. Owed in all now: EUR\s7\.50\./,
    );
  });

  it("collects that fee alone, in cash by default, and closes", async () => {
    answers(answer({ fee: FEE }));
    api.on(PAYMENTS, { status: 201, body: {} }, "POST");
    openDesk();
    const user = await scan();
    const popup = await thePopup();

    await user.click(
      within(popup).getByRole("button", { name: "Collected now" }),
    );

    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "Fee charged" })).toBeNull(),
    );
    const [paid] = bodiesTo(PAYMENTS);
    expect(paid).toMatchObject({ total_minor: 250, method: "cash" });
    expect(paid).toMatchObject({ fee_ids: [41] });
  });

  it("sends the method chosen", async () => {
    answers(answer({ fee: FEE }));
    api.on(PAYMENTS, { status: 201, body: {} }, "POST");
    openDesk();
    const user = await scan();
    const popup = await thePopup();

    await user.selectOptions(within(popup).getByRole("combobox"), "card");
    await user.click(
      within(popup).getByRole("button", { name: "Collected now" }),
    );

    await waitFor(() => expect(bodiesTo(PAYMENTS)).toHaveLength(1));
    expect(bodiesTo(PAYMENTS)[0]).toMatchObject({ method: "card" });
  });

  it("leaves the fee open, sending nothing, and does not open again", async () => {
    answers(answer({ fee: FEE }));
    openDesk();
    const user = await scan();
    const popup = await thePopup();
    await user.click(within(popup).getByRole("button", { name: "Leave open" }));
    answers(answer({ outcome: "lent" }));

    await scan();

    expect(await screen.findByText("Lent.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Fee charged" })).toBeNull();
    expect(bodiesTo(PAYMENTS)).toEqual([]);
  });
});

describe("Scan with a phone", () => {
  const MINT = "/api/loans/desk/patrons/7/hold";
  const HOLD_CODE = "HOLD0123456789ABCDEFGHJK";
  const EXPIRES = "2026-12-11T10:10:00Z";

  it("makes a code for this patron and shows it as a QR code and in text", async () => {
    api.on(MINT, { body: { code: HOLD_CODE, expires_at: EXPIRES } }, "POST");
    openDesk();

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Scan with a phone" }));

    const dialog = await screen.findByRole("dialog", {
      name: "Scan with a phone",
    });
    expect(
      await within(dialog).findByLabelText("Hold code for this patron"),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(HOLD_CODE)).toBeInTheDocument();
    expect(dialog).toHaveTextContent(
      `It works once, until ${hourMinute(EXPIRES, Locale.en)}.`,
    );
    expect(bodiesTo(MINT)).toHaveLength(1);
  });

  it("draws the code it was given into the QR code, so a phone reads that code", async () => {
    api.on(MINT, { body: { code: HOLD_CODE, expires_at: EXPIRES } }, "POST");
    openDesk();

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Scan with a phone" }));
    const drawn = await screen.findByLabelText("Hold code for this patron");
    const { container } = render(<QrCode value={HOLD_CODE} label="" />);

    expect(drawn.innerHTML).toBe(container.querySelector("svg")!.innerHTML);
  });

  it("makes a new code each time it opens, since a code works once", async () => {
    api.on(MINT, { body: { code: HOLD_CODE, expires_at: EXPIRES } }, "POST");
    openDesk();
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Scan with a phone" }));
    const dialog = await screen.findByRole("dialog", {
      name: "Scan with a phone",
    });
    await within(dialog).findByText(HOLD_CODE);
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Scan with a phone" }));

    await waitFor(() => expect(bodiesTo(MINT)).toHaveLength(2));
  });
});
