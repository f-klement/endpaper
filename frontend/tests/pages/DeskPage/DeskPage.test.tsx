/**
 * The circulation desk page: a scan sent as the mode says, the copies a scan
 * names offered to pick from, refusals worded by their code or status, a
 * repeated read acted on once, and a held card's fees due mark with the
 * payment panel behind it.
 */

import { onlineManager } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { Locale, type DeskCopyOut } from "../../../src/api/generated/model";
import { de } from "../../../src/i18n/de";
import { hourMinute } from "../../../src/lib/date";
import DeskPage from "../../../src/pages/DeskPage";
import { installCamera } from "../../doubles/camera";
import { decodeFromStream, emitBarcode } from "../../doubles/zxing";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";
import { loadLazyImportsOf } from "../../lazyImports";

let api: MockApi;

/** An issued library card number, from the conformance case file. */
const CARD = "41234567895";
/** A second sound card: lead `4`, nine zeros, Damm check digit `5`. */
const OTHER_CARD = "40000000005";
const ISBN = "9780306406157";
/** A second sound ISBN, for a label beside the first. */
const OTHER_ISBN = "9780140449136";

function copy(overrides: Partial<DeskCopyOut> = {}): DeskCopyOut {
  return { book_id: 1, title: "Piranesi", is_out: false, ...overrides };
}

async function scan(code: string) {
  const user = userEvent.setup();
  await user.type(
    screen.getByLabelText("Accession number or ISBN"),
    `${code}{Enter}`,
  );
  return user;
}

/** Opens check out as an admin, who alone passes a loan limit. */
async function checkout() {
  renderWithProviders(<DeskPage canCheckOut isAdmin />);
  await userEvent.setup().click(screen.getByRole("tab", { name: "Check out" }));
}

/** A wedge scan into the code field, by `fireEvent`, for a test on a fake clock. */
function wedge(code: string) {
  const field = screen.getByLabelText("Accession number or ISBN");
  fireEvent.change(field, { target: { value: code } });
  fireEvent.submit(field.closest("form")!);
}

/** The desk refusing a renewal because the loan is a reading room loan. */
function refuseRenewal() {
  api.on("/api/loans/desk/renew", {
    status: 409,
    body: {
      detail: {
        message: "A reading room loan is not renewed.",
        code: "reading_room",
      },
    },
  });
}

/**
 * The desk refusing a checkout of a copy still out, and refusing it again with
 * `code` once the scan acknowledges the copy is still out.
 */
function refuseStillOut(code: string) {
  api.on("/api/loans/desk/checkout", (_url, init) =>
    JSON.parse(String(init.body)).acknowledge_still_out
      ? { status: 409, body: { detail: { message: "x", code } } }
      : {
          status: 409,
          body: { detail: { message: "x", code: "already_out" } },
        },
  );
}

const checkouts = () =>
  api.calls.filter((call) => call.url.includes("/desk/checkout"));

/** What a held answer's resolver is until its request is made. */
function nothing() {}

/** Minutes passing on a fake clock, inside `act` so the timers' renders land. */
function minutesPass(minutes: number) {
  act(() => {
    vi.advanceTimersByTime(minutes * 60 * 1000);
  });
}

beforeEach(() => {
  api = mockApi();
  // A held card is read for its fees due mark; owing nothing unless a test says.
  api.on("/api/loans/desk/card", { body: { patron_id: 7, fees_due: false } });
  installCamera();
});

// The scanner's decoder loads on the first camera press; pay for that load here,
// not inside a test's waitFor (see lazyImports.ts).
beforeAll(() => loadLazyImportsOf("pages/DeskPage/DeskPage.tsx"));

describe("DeskPage", () => {
  it("draws the scanning strip with the desk as the current mode", () => {
    renderWithProviders(<DeskPage canCheckOut={false} />);

    const current = within(
      screen.getByRole("navigation", { name: "What a scan does here" }),
    )
      .getAllByRole("link")
      .filter((link) => link.getAttribute("aria-current") === "page");
    expect(current.map((link) => link.textContent)).toEqual(["Desk"]);
  });

  it("sends a scanned code as a return and shows the copy back on the shelf", async () => {
    api.on("/api/loans/desk/return", {
      body: { outcome: "done", copies: [copy()] },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await scan("9780306406157");

    expect(await screen.findByText("Done.")).toBeInTheDocument();
    expect(screen.getByText("On the shelf")).toBeInTheDocument();
    expect(api.lastCall("/api/loans/desk/return", "POST")?.body).toEqual({
      scanned: "9780306406157",
    });
  });

  it("shows a returned copy the server marks as being reshelved as being reshelved, not on the shelf", async () => {
    api.on("/api/loans/desk/return", {
      body: { outcome: "done", copies: [copy({ is_reshelving: true })] },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await scan(ISBN);

    expect(await screen.findByText("Being reshelved")).toBeInTheDocument();
    expect(screen.queryByText("On the shelf")).not.toBeInTheDocument();
  });

  it("says a returned copy is held for the next in line by surname and initial alone", async () => {
    api.on("/api/loans/desk/return", {
      body: {
        outcome: "held",
        copies: [copy()],
        held: { pickup_id: 3, surname: "Lindqvist", initial: "A" },
      },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await scan(ISBN);

    expect(
      await screen.findByText(
        "Put the copy aside for collection: held for LINDQVIST, A.",
      ),
    ).toBeInTheDocument();
  });

  it("uppercases a held copy's surname in the app's language, not the browser's", async () => {
    api.on("/api/loans/desk/return", {
      body: {
        outcome: "held",
        copies: [copy()],
        held: { pickup_id: 3, surname: "Lindqvist", initial: "A" },
      },
    });
    // No runtime here is Turkish, so the argument is the only witness.
    const upper = vi.spyOn(String.prototype, "toLocaleUpperCase");
    try {
      renderWithProviders(<DeskPage canCheckOut={false} />);
      await scan(ISBN);
      await screen.findByText(/LINDQVIST/);

      expect(upper).toHaveBeenCalledWith(Locale.en);
    } finally {
      upper.mockRestore();
    }
  });

  it("names a held copy's patron known by one name by the surname alone", async () => {
    api.on("/api/loans/desk/return", {
      body: {
        outcome: "held",
        copies: [copy()],
        held: { pickup_id: 3, surname: "Lindqvist", initial: null },
      },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await scan(ISBN);

    expect(
      await screen.findByText(
        "Put the copy aside for collection: held for LINDQVIST.",
      ),
    ).toBeInTheDocument();
  });

  it("puts a held copy on the counter from the desk's answer with one request", async () => {
    api.on("/api/loans/desk/return", {
      body: {
        outcome: "held",
        copies: [copy()],
        held: { pickup_id: 3, surname: "Lindqvist", initial: "A" },
      },
    });
    api.on(
      "/api/pickups/3/ready",
      {
        body: {
          id: 3,
          book_id: 1,
          state: "ready",
          ready_at: "2026-12-02T10:00:00Z",
          expires_at: "2026-12-09T10:00:00Z",
          put_back_at: null,
          passed_on_to_book_id: null,
          held_for: null,
        },
      },
      "POST",
    );
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await scan(ISBN);
    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Ready" }));

    expect(await screen.findByText(/^Ready until /)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ready" })).toBeNull();
    expect(
      api.calls.filter((call) => call.url.includes("/api/pickups/3/ready")),
    ).toHaveLength(1);
  });

  it("offers the copies a scan names and sends the one picked", async () => {
    api.on("/api/loans/desk/return", {
      body: {
        outcome: "choose",
        copies: [copy({ is_out: true }), copy({ book_id: 2, is_out: true })],
      },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    const user = await scan("9780306406157");
    const picks = await screen.findAllByRole("button", { name: "This one" });
    await user.click(picks[1]!);

    expect(api.lastCall("/api/loans/desk/return", "POST")?.body).toEqual({
      book_id: 2,
    });
  });

  it("words a refusal by the code the server sent", async () => {
    api.on("/api/loans/desk/return", {
      status: 409,
      body: { detail: { message: "x", code: "not_out" } },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await scan("9780306406157");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This copy is not out.",
    );
  });

  it("words a 403 on renew as another member's loan", async () => {
    api.on("/api/loans/desk/renew", {
      status: 403,
      body: { detail: "A member renews only a loan made to them." },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await userEvent.setup().click(screen.getByRole("tab", { name: "Renew" }));
    await scan("9780306406157");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "You may renew only a loan made to you.",
    );
  });

  it("words a renewal refused for a waiting queue without naming anybody", async () => {
    api.on("/api/loans/desk/renew", {
      status: 409,
      body: {
        detail: {
          message: "Somebody is waiting for this title.",
          code: "wanted",
        },
      },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await userEvent.setup().click(screen.getByRole("tab", { name: "Renew" }));
    await scan(ISBN);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Somebody is waiting for this title, so this loan cannot be renewed.",
    );
  });

  describe("a reading room loan", () => {
    const CLOSING = "2026-08-19T16:00:00Z";

    it("words a renewal refused for a reading room loan", async () => {
      refuseRenewal();
      renderWithProviders(<DeskPage canCheckOut={false} />);
      await userEvent.setup().click(screen.getByRole("tab", { name: "Renew" }));
      await scan(ISBN);

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "A reading room loan is for the day and is not renewed.",
      );
    });

    it("words a renewal refused for a reading room loan in German", async () => {
      refuseRenewal();
      renderWithProviders(<DeskPage canCheckOut={false} />, {
        locale: Locale.de,
      });
      await userEvent
        .setup()
        .click(screen.getByRole("tab", { name: de["desk.mode.renew"] }));
      await userEvent
        .setup()
        .type(screen.getByLabelText(de["desk.code"]), `${ISBN}{Enter}`);

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Eine Lesesaalausleihe gilt für den Tag und wird nicht verlängert.",
      );
    });

    it("says a copy held for a reading room shelf is read in the room", async () => {
      api.on("/api/loans/desk/return", {
        body: {
          outcome: "held",
          copies: [copy()],
          held: {
            pickup_id: 3,
            surname: "Lindqvist",
            initial: "A",
            in_building: true,
          },
        },
      });
      renderWithProviders(<DeskPage canCheckOut={false} />);
      await scan(ISBN);

      expect(
        await screen.findByText(
          "Put the copy aside for collection: held for LINDQVIST, A. It is to be read in the reading room: lent for the day once collected.",
        ),
      ).toBeInTheDocument();
    });

    it("says nothing of the reading room for a copy held to go home", async () => {
      api.on("/api/loans/desk/return", {
        body: {
          outcome: "held",
          copies: [copy()],
          held: {
            pickup_id: 3,
            surname: "Lindqvist",
            initial: "A",
            in_building: false,
          },
        },
      });
      renderWithProviders(<DeskPage canCheckOut={false} />);
      await scan(ISBN);

      await screen.findByText(/LINDQVIST/);
      expect(screen.queryByText(/reading room/)).not.toBeInTheDocument();
    });

    it("gives an out reading room copy the hour it is back by", async () => {
      api.on("/api/loans/desk/return", {
        body: {
          outcome: "choose",
          copies: [
            copy({ is_out: true, in_building: true, due_at: CLOSING }),
            copy({ book_id: 2 }),
          ],
        },
      });
      renderWithProviders(<DeskPage canCheckOut={false} />);
      await scan(ISBN);

      expect(
        await screen.findByText(
          new RegExp(`Reading room, back by ${hourMinute(CLOSING, Locale.en)}`),
        ),
      ).toBeInTheDocument();
    });
  });

  it("words a renewal refused for a loan claimed returned", async () => {
    api.on("/api/loans/desk/renew", {
      status: 409,
      body: { detail: { message: "x", code: "claimed_returned" } },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await userEvent.setup().click(screen.getByRole("tab", { name: "Renew" }));
    await scan(ISBN);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This loan is claimed returned: withdraw the claim before renewing it.",
    );
  });

  it("words a renewal refused before the loan rule's wait ends", async () => {
    api.on("/api/loans/desk/renew", {
      status: 409,
      body: { detail: { message: "x", code: "too_soon" } },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await userEvent.setup().click(screen.getByRole("tab", { name: "Renew" }));
    await scan(ISBN);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This loan may not be renewed yet: its loan rule allows a renewal only in the last days before it is due.",
    );
  });

  it("says a renewal cut short by the hard due date is due then", async () => {
    api.on("/api/loans/desk/renew", {
      body: { outcome: "done", copies: [copy()], at_hard_due_date: true },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Renew" }));
    await scan(ISBN);

    expect(
      await screen.findByText(
        "Due at the hard due date of the patron's category.",
      ),
    ).toBeInTheDocument();
  });

  it("says nothing of a hard due date on a renewal that did not reach it", async () => {
    api.on("/api/loans/desk/renew", {
      body: { outcome: "done", copies: [copy()], at_hard_due_date: false },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await userEvent.setup().click(screen.getByRole("tab", { name: "Renew" }));
    await scan(ISBN);

    expect(await screen.findByText("Done.")).toBeInTheDocument();
    expect(screen.queryByText(/hard due date/)).not.toBeInTheDocument();
  });

  it("words a renewal refused for a loan claimed returned in German", async () => {
    api.on("/api/loans/desk/renew", {
      status: 409,
      body: { detail: { message: "x", code: "claimed_returned" } },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />, {
      locale: Locale.de,
    });
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: de["desk.mode.renew"] }));
    await user.type(screen.getByLabelText(de["desk.code"]), `${ISBN}{Enter}`);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Diese Ausleihe ist als zurückgegeben gemeldet: vor dem Verlängern die Meldung zurücknehmen.",
    );
  });

  it("says a refund is due on a found copy whose replacement was paid, naming no amount", async () => {
    api.on("/api/loans/desk/return", {
      body: { outcome: "done", copies: [copy()], refund_due: true },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await scan(ISBN);

    expect(
      await screen.findByText("A refund is due on it, from the patron's fees."),
    ).toBeInTheDocument();
  });

  it("a found copy put aside for a hold still says a refund is due", async () => {
    api.on("/api/loans/desk/return", {
      body: {
        outcome: "held",
        copies: [copy()],
        held: { pickup_id: 3, surname: "Lindqvist", initial: "A" },
        refund_due: true,
      },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await scan(ISBN);

    expect(
      await screen.findByText(
        "Put the copy aside for collection: held for LINDQVIST, A.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("A refund is due on it, from the patron's fees."),
    ).toBeInTheDocument();
  });

  it("says no refund is due on a return that owes none", async () => {
    api.on("/api/loans/desk/return", {
      body: { outcome: "done", copies: [copy()], refund_due: false },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await scan(ISBN);

    expect(await screen.findByText("Done.")).toBeInTheDocument();
    expect(screen.queryByText(/A refund is due/)).not.toBeInTheDocument();
  });

  it("leaves a 403 on checkout in the server's own words", async () => {
    api.on("/api/loans/desk/checkout", {
      status: 403,
      body: { detail: "Admin access required" },
    });
    renderWithProviders(<DeskPage canCheckOut />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Check out" }));
    await user.type(screen.getByLabelText("Library card"), "C1");
    await scan("9780306406157");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Admin access required");
    expect(alert).not.toHaveTextContent(
      "You may renew only a loan made to you.",
    );
  });

  it("words a code nothing on the shelf carries", async () => {
    api.on("/api/loans/desk/return", {
      status: 404,
      body: { detail: "Book not found" },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await scan("9780306406157");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Nothing on the shelf carries that code",
    );
  });

  it("acts once on a code the scanner types twice", async () => {
    // A handheld scanner that double reads ends each read with Enter, and the
    // server refuses nothing about a second renewal.
    api.on("/api/loans/desk/renew", {
      body: { outcome: "done", copies: [copy({ is_out: true })] },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await userEvent.setup().click(screen.getByRole("tab", { name: "Renew" }));
    await scan("9780306406157");
    await scan("9780306406157");

    await screen.findByText("Done.");
    const renewals = api.calls.filter((call) =>
      call.url.includes("/desk/renew"),
    );
    expect(renewals).toHaveLength(1);
  });

  it("words a station's refusal of a copy on a reserved shelf", async () => {
    api.on("/api/loans/desk/checkout", {
      status: 409,
      body: { detail: { message: "x", code: "reserved_at_a_station" } },
    });
    renderWithProviders(<DeskPage canCheckOut />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Check out" }));
    await user.type(screen.getByLabelText("Library card"), "C1");
    await scan("9780306406157");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This copy is on a reserved shelf and is not lent at a station.",
    );
  });

  it("says a member's checkout of an approval copy went to an admin rather than out", async () => {
    api.on("/api/loans/desk/checkout", {
      status: 202,
      body: { outcome: "requested", copies: [copy()], request: null },
    });
    renderWithProviders(<DeskPage canCheckOut />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Check out" }));
    await user.type(screen.getByLabelText("Library card"), CARD);
    await scan(ISBN);

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Sent to an admin for approval.",
    );
  });

  it("words a station's refusal of a copy on an approval shelf", async () => {
    api.on("/api/loans/desk/checkout", {
      status: 409,
      body: { detail: { message: "x", code: "approval_at_a_station" } },
    });
    renderWithProviders(<DeskPage canCheckOut />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Check out" }));
    await user.type(screen.getByLabelText("Library card"), "C1");
    await scan("9780306406157");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This copy is lent only with an admin's approval and not at a station.",
    );
  });

  it("words a checkout of a copy the member already asked an admin for", async () => {
    api.on("/api/loans/desk/checkout", {
      status: 409,
      body: { detail: { message: "x", code: "loan_already_requested" } },
    });
    renderWithProviders(<DeskPage canCheckOut />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Check out" }));
    await user.type(screen.getByLabelText("Library card"), "C1");
    await scan("9780306406157");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A request to lend this copy is already waiting for an admin.",
    );
  });

  it("words a blocked card at checkout and offers no way past it", async () => {
    api.on("/api/loans/desk/checkout", {
      status: 409,
      body: { detail: { message: "x", code: "patron_blocked" } },
    });
    renderWithProviders(<DeskPage canCheckOut />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Check out" }));
    await user.type(screen.getByLabelText("Library card"), "C1");
    await scan("9780306406157");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "This card is blocked from borrowing. The patron's record says why.",
    );
    expect(within(alert).queryByRole("button")).toBeNull();
  });

  it("words the refusal of a copy on a restricted shelf", async () => {
    api.on("/api/loans/desk/checkout", {
      status: 409,
      body: { detail: { message: "x", code: "restricted" } },
    });
    renderWithProviders(<DeskPage canCheckOut />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Check out" }));
    await user.type(screen.getByLabelText("Library card"), "C1");
    await scan("9780306406157");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This copy is on a restricted shelf and is not lent.",
    );
  });

  it.each([
    [
      "already_out",
      "This copy is still on loan. Return it before lending it again.",
    ],
    ["held_for_another", "This copy is set aside for another reader."],
  ])("words the %s refusal at checkout", async (code, worded) => {
    api.on("/api/loans/desk/checkout", {
      status: 409,
      body: { detail: { message: "x", code } },
    });
    renderWithProviders(<DeskPage canCheckOut />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Check out" }));
    await user.type(screen.getByLabelText("Library card"), "C1");
    await scan("9780306406157");

    expect(await screen.findByRole("alert")).toHaveTextContent(worded);
  });

  it("offers check out to an admin alone", () => {
    renderWithProviders(<DeskPage canCheckOut={false} />);
    expect(screen.queryByRole("tab", { name: "Check out" })).toBeNull();
  });

  it("sends the card with a check out", async () => {
    api.on("/api/loans/desk/checkout", {
      body: { outcome: "done", copies: [copy({ is_out: true })] },
    });
    renderWithProviders(<DeskPage canCheckOut />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Check out" }));
    await user.type(screen.getByLabelText("Library card"), "C1");
    await scan("9780306406157");

    expect(await screen.findByText("Out")).toBeInTheDocument();
    expect(api.lastCall("/api/loans/desk/checkout", "POST")?.body).toEqual({
      scanned: "9780306406157",
      card_number: "C1",
      acknowledge_not_lendable: false,
      acknowledge_damaged: false,
      acknowledge_fees_due: false,
      acknowledge_limit: false,
      acknowledge_still_out: false,
    });
  });

  it("shows a returned copy's alert and what goes out with it", async () => {
    api.on("/api/loans/desk/return", {
      body: {
        outcome: "done",
        copies: [copy({ alert: "Map in the pocket", materials: "1 CD" })],
      },
    });
    renderWithProviders(<DeskPage canCheckOut />);
    await scan(ISBN);

    expect(
      await screen.findByText("Alert: Map in the pocket"),
    ).toBeInTheDocument();
    expect(screen.getByText("Goes with it: 1 CD")).toBeInTheDocument();
  });

  it("sends the due date picked with a check out, as the day's last second", async () => {
    api.on("/api/loans/desk/checkout", {
      body: { outcome: "done", copies: [copy({ is_out: true })] },
    });
    await checkout();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Library card"), "C1");
    // Clicking into the date moves the focus, which commits the card typed.
    const due = screen.getByLabelText("Due date, if not the usual one");
    await user.click(due);
    fireEvent.change(due, {
      target: { value: "2026-12-10" },
    });
    await scan(ISBN);

    await screen.findByText("Out");
    expect(api.lastCall("/api/loans/desk/checkout", "POST")?.body).toEqual(
      expect.objectContaining({
        card_number: "C1",
        due_at: new Date("2026-12-10T23:59:59").toISOString(),
      }),
    );
  });

  it("lends a wedge scan typed a second after a full date to that date", async () => {
    api.on("/api/loans/desk/checkout", {
      body: { outcome: "done", copies: [copy({ is_out: true })] },
    });
    await checkout();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      wedge(CARD);
      const due = screen.getByLabelText("Due date, if not the usual one");
      due.focus();
      // Typed, not picked: a pick hands the focus on at once.
      fireEvent.keyDown(due, { key: "0" });
      fireEvent.change(due, { target: { value: "2026-12-10" } });
      act(() => {
        vi.advanceTimersByTime(1000);
      });
      // A wedge types where the focus is: no click on the code field.
      expect(screen.getByLabelText("Accession number or ISBN")).toHaveFocus();
      wedge(ISBN);

      await vi.waitFor(() =>
        expect(api.lastCall("/api/loans/desk/checkout", "POST")?.body).toEqual(
          expect.objectContaining({
            scanned: ISBN,
            due_at: new Date("2026-12-10T23:59:59").toISOString(),
          }),
        ),
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps the focus in the due date while a day of it is retyped", async () => {
    await checkout();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      const due = screen.getByLabelText("Due date, if not the usual one");
      due.focus();
      fireEvent.change(due, { target: { value: "2026-12-10" } });
      act(() => {
        vi.advanceTimersByTime(5000);
      });
      due.focus();
      // Retyping the 15th: the first digit already makes a full date.
      fireEvent.keyDown(due, { key: "1" });
      fireEvent.change(due, { target: { value: "2026-12-01" } });
      act(() => {
        vi.advanceTimersByTime(900);
      });
      fireEvent.keyDown(due, { key: "5" });
      fireEvent.change(due, { target: { value: "2026-12-15" } });
      act(() => {
        vi.advanceTimersByTime(900);
      });

      expect(due).toHaveFocus();
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps the focus in a typed due date while a key moves between its segments", async () => {
    await checkout();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      const due = screen.getByLabelText("Due date, if not the usual one");
      due.focus();
      fireEvent.keyDown(due, { key: "0" });
      fireEvent.change(due, { target: { value: "2026-12-10" } });
      act(() => {
        vi.advanceTimersByTime(900);
      });
      fireEvent.keyDown(due, { key: "ArrowLeft" });
      act(() => {
        vi.advanceTimersByTime(900);
      });

      expect(due).toHaveFocus();
    } finally {
      vi.useRealTimers();
    }
  });

  it("leaves the focus where it went when a typed due date settles", async () => {
    await checkout();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      const due = screen.getByLabelText("Due date, if not the usual one");
      due.focus();
      fireEvent.keyDown(due, { key: "0" });
      fireEvent.change(due, { target: { value: "2026-12-10" } });
      const card = screen.getByLabelText("Library card");
      card.focus();
      act(() => {
        vi.advanceTimersByTime(1000);
      });

      expect(card).toHaveFocus();
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps the focus in the due date when a date typed only in part settles", async () => {
    await checkout();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      const due = screen.getByLabelText("Due date, if not the usual one");
      due.focus();
      // One digit of the day: the field reports no date yet.
      fireEvent.keyDown(due, { key: "1" });
      fireEvent.change(due, { target: { value: "" } });
      act(() => {
        vi.advanceTimersByTime(1000);
      });

      expect(due).toHaveFocus();
    } finally {
      vi.useRealTimers();
    }
  });

  it("hands the focus to the code field at once on a due date picked from the calendar", async () => {
    await checkout();
    const due = screen.getByLabelText("Due date, if not the usual one");
    due.focus();

    fireEvent.change(due, { target: { value: "2026-12-10" } });

    expect(screen.getByLabelText("Accession number or ISBN")).toHaveFocus();
  });

  it("hands the focus on at once on a calendar pick after Enter left the due date", async () => {
    await checkout();
    const due = screen.getByLabelText("Due date, if not the usual one");
    due.focus();
    // Enter moves the focus on its keydown, so its keyup lands elsewhere.
    fireEvent.keyDown(due, { key: "Enter" });
    due.focus();

    fireEvent.change(due, { target: { value: "2026-12-10" } });

    expect(screen.getByLabelText("Accession number or ISBN")).toHaveFocus();
  });

  it("hands the focus back to the code field on Enter in the due date", async () => {
    await checkout();
    const due = screen.getByLabelText("Due date, if not the usual one");
    due.focus();

    fireEvent.keyDown(due, { key: "Enter" });

    expect(screen.getByLabelText("Accession number or ISBN")).toHaveFocus();
  });

  it("forgets the day picked once another card is typed", async () => {
    await checkout();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Library card"), "C1");
    const due = screen.getByLabelText("Due date, if not the usual one");
    await user.click(due);
    fireEvent.change(due, { target: { value: "2026-12-10" } });

    await user.type(screen.getByLabelText("Library card"), "C2");

    expect(screen.getByLabelText("Due date, if not the usual one")).toHaveValue(
      "",
    );
  });

  it("words a due date refused past the hard due date", async () => {
    api.on("/api/loans/desk/checkout", {
      status: 422,
      body: {
        detail: [
          {
            type: "past_hard_due_date",
            loc: ["body", "due_at"],
            msg: "The date is past the hard due date of the borrower's terms.",
          },
        ],
      },
    });
    await checkout();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Library card"), "C1");
    // Clicking into the date moves the focus, which commits the card typed.
    const due = screen.getByLabelText("Due date, if not the usual one");
    await user.click(due);
    fireEvent.change(due, {
      target: { value: "2027-06-01" },
    });
    await scan(ISBN);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "past the hard due date of the patron's category",
    );
  });

  it("acts once on a label the camera keeps reporting", async () => {
    // The camera reports a barcode on every frame it stays in view; acting on
    // each report would renew one loan several times.
    api.on("/api/loans/desk/renew", {
      body: { outcome: "done", copies: [copy({ is_out: true })] },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Renew" }));
    await user.click(screen.getByRole("button", { name: "Use the camera" }));
    await waitFor(() => expect(decodeFromStream).toHaveBeenCalled());

    act(() => {
      emitBarcode("9780306406157");
      emitBarcode("9780306406157");
    });

    await screen.findByText("Done.");
    const renewals = api.calls.filter((call) =>
      call.url.includes("/desk/renew"),
    );
    expect(renewals).toHaveLength(1);
  });

  describe("the library card", () => {
    it("sends one check out carrying a card a wedge typed into the code field", async () => {
      api.on("/api/loans/desk/checkout", {
        body: { outcome: "done", copies: [copy({ is_out: true })] },
      });
      await checkout();
      await scan(CARD);
      await scan(ISBN);

      await screen.findByText("Out");
      expect(checkouts().map((call) => call.body)).toEqual([
        {
          scanned: ISBN,
          card_number: CARD,
          acknowledge_not_lendable: false,
          acknowledge_damaged: false,
          acknowledge_fees_due: false,
          acknowledge_limit: false,
          acknowledge_still_out: false,
        },
      ]);
    });

    it("holds a card the camera reads", async () => {
      await checkout();
      await userEvent
        .setup()
        .click(screen.getByRole("button", { name: "Use the camera" }));
      await waitFor(() => expect(decodeFromStream).toHaveBeenCalled());

      act(() => emitBarcode(CARD));

      expect(await screen.findByText("Card ending 7895")).toBeInTheDocument();
      expect(checkouts()).toHaveLength(0);
    });

    it("moves to the code field on Enter in the card field", async () => {
      await checkout();
      const user = userEvent.setup();
      await user.type(screen.getByLabelText("Library card"), `${CARD}{Enter}`);

      expect(screen.getByLabelText("Accession number or ISBN")).toHaveFocus();
      expect(screen.getByText("Card ending 7895")).toBeInTheDocument();
      expect(checkouts()).toHaveLength(0);
    });

    it("drops a held card after two minutes without a scan", async () => {
      await checkout();
      vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
      try {
        wedge(CARD);
        act(() => {
          vi.advanceTimersByTime(2 * 60 * 1000 - 1);
        });
        expect(screen.getByText("Card ending 7895")).toBeInTheDocument();
        act(() => {
          vi.advanceTimersByTime(1);
        });
        expect(screen.queryByText("Card ending 7895")).toBeNull();
      } finally {
        vi.useRealTimers();
      }
    });

    it("drops a held card on a change of mode", async () => {
      await checkout();
      await scan(CARD);
      const user = userEvent.setup();
      await user.click(screen.getByRole("tab", { name: "Return" }));
      await user.click(screen.getByRole("tab", { name: "Check out" }));

      expect(screen.queryByText("Card ending 7895")).toBeNull();
    });

    it("refuses a copy in check out before a card is held", async () => {
      await checkout();
      await scan(ISBN);

      expect(screen.getByRole("alert")).toHaveTextContent(
        "Scan the card first.",
      );
      expect(checkouts()).toHaveLength(0);
    });

    it("refuses a card in return without asking the server", async () => {
      renderWithProviders(<DeskPage canCheckOut />);
      await scan(CARD);

      expect(screen.getByRole("alert")).toHaveTextContent(
        "That is a library card.",
      );
      expect(
        api.calls.filter((call) => call.url.includes("/desk/")),
      ).toHaveLength(0);
    });

    it("shows a held card by its last four digits and asks for no patron", async () => {
      await checkout();
      await scan(CARD);

      expect(screen.getByText("Card ending 7895")).toBeInTheDocument();
      expect(document.body).not.toHaveTextContent(CARD);
      expect(
        api.calls.filter((call) => call.url.includes("/api/patrons")),
      ).toHaveLength(0);
    });

    it("words a held card in German", async () => {
      renderWithProviders(<DeskPage canCheckOut />, { locale: Locale.de });
      await userEvent
        .setup()
        .click(screen.getByRole("tab", { name: "Ausleihen" }));
      await userEvent
        .setup()
        .type(
          screen.getByLabelText("Zugangsnummer oder ISBN"),
          `${CARD}{Enter}`,
        );

      expect(screen.getByText("Ausweis mit Endung 7895")).toBeInTheDocument();
    });

    it("lends on a second card scanned in place of the first", async () => {
      api.on("/api/loans/desk/checkout", {
        body: { outcome: "done", copies: [copy({ is_out: true })] },
      });
      await checkout();
      await scan(CARD);
      await scan(OTHER_CARD);
      await scan(ISBN);

      await screen.findByText("Out");
      expect(checkouts().map((call) => call.body)).toEqual([
        {
          scanned: ISBN,
          card_number: OTHER_CARD,
          acknowledge_not_lendable: false,
          acknowledge_damaged: false,
          acknowledge_fees_due: false,
          acknowledge_limit: false,
          acknowledge_still_out: false,
        },
      ]);
    });

    it("lets go of a held card once another is being typed into the card field", async () => {
      // A camera scan lands while the typed card is not yet committed, so
      // lending then would lend on the card held before it.
      await checkout();
      await scan(CARD);
      fireEvent.change(screen.getByLabelText("Library card"), {
        target: { value: OTHER_CARD },
      });
      wedge(ISBN);

      expect(screen.getByRole("alert")).toHaveTextContent(
        "Scan the card first.",
      );
      expect(checkouts()).toHaveLength(0);
    });

    it("counts the two minutes from the last scan, not from the card", async () => {
      api.on("/api/loans/desk/checkout", {
        body: { outcome: "done", copies: [copy({ is_out: true })] },
      });
      await checkout();
      vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
      try {
        wedge(CARD);
        act(() => {
          vi.advanceTimersByTime(90 * 1000);
        });
        wedge(ISBN);
        act(() => {
          vi.advanceTimersByTime(90 * 1000);
        });
        expect(screen.getByText("Card ending 7895")).toBeInTheDocument();
      } finally {
        vi.useRealTimers();
      }
    });

    it("takes the request for a card down once the card is scanned", async () => {
      await checkout();
      await scan(ISBN);
      await scan(CARD);

      expect(screen.getByText("Card ending 7895")).toBeInTheDocument();
      expect(screen.queryByRole("alert")).toBeNull();
    });

    it("lends a copy rescanned at once after it was refused for want of a card", async () => {
      api.on("/api/loans/desk/checkout", {
        body: { outcome: "done", copies: [copy({ is_out: true })] },
      });
      await checkout();
      await scan(ISBN);
      await userEvent
        .setup()
        .type(screen.getByLabelText("Library card"), `${CARD}{Enter}`);
      await scan(ISBN);

      await screen.findByText("Out");
      expect(checkouts().map((call) => call.body)).toEqual([
        {
          scanned: ISBN,
          card_number: CARD,
          acknowledge_not_lendable: false,
          acknowledge_damaged: false,
          acknowledge_fees_due: false,
          acknowledge_limit: false,
          acknowledge_still_out: false,
        },
      ]);
    });

    it("leaves the last answer off the screen beside a refusal made here", async () => {
      api.on("/api/loans/desk/return", {
        body: { outcome: "done", copies: [copy()] },
      });
      renderWithProviders(<DeskPage canCheckOut />);
      await scan(ISBN);
      await screen.findByText("Done.");
      await scan(CARD);

      expect(screen.getByRole("alert")).toHaveTextContent(
        "That is a library card.",
      );
      expect(screen.queryByText("Done.")).toBeNull();
      expect(screen.queryByText("Piranesi")).toBeNull();
    });

    describe("lending a copy not for lending", () => {
      beforeEach(() => {
        api.on("/api/loans/desk/checkout", (_url, init) =>
          JSON.parse(String(init.body)).acknowledge_not_lendable
            ? { body: { outcome: "done", copies: [copy({ is_out: true })] } }
            : {
                status: 409,
                body: { detail: { message: "x", code: "not_lendable" } },
              },
        );
      });

      it("lends anyway on the card still held", async () => {
        await checkout();
        await scan(CARD);
        await scan(ISBN);
        await userEvent
          .setup()
          .click(await screen.findByRole("button", { name: "Lend it anyway" }));

        await screen.findByText("Out");
        expect(checkouts().map((call) => call.body)).toEqual([
          {
            scanned: ISBN,
            card_number: CARD,
            acknowledge_not_lendable: false,
            acknowledge_damaged: false,
            acknowledge_fees_due: false,
            acknowledge_limit: false,
            acknowledge_still_out: false,
          },
          {
            scanned: ISBN,
            card_number: CARD,
            acknowledge_not_lendable: true,
            acknowledge_damaged: false,
            acknowledge_fees_due: false,
            acknowledge_limit: false,
            acknowledge_still_out: false,
          },
        ]);
      });

      it("offers no lending anyway once the next patron's card is held", async () => {
        await checkout();
        await scan(CARD);
        await scan(ISBN);
        await screen.findByRole("button", { name: "Lend it anyway" });
        await scan(OTHER_CARD);

        expect(screen.getByText("Card ending 0005")).toBeInTheDocument();
        expect(
          screen.queryByRole("button", { name: "Lend it anyway" }),
        ).toBeNull();
      });
    });

    describe("lending a copy marked damaged", () => {
      beforeEach(() => {
        api.on("/api/loans/desk/checkout", (_url, init) =>
          JSON.parse(String(init.body)).acknowledge_damaged
            ? { body: { outcome: "done", copies: [copy({ is_out: true })] } }
            : {
                status: 409,
                body: { detail: { message: "x", code: "damaged" } },
              },
        );
      });

      it("warns, and lends once confirmed with that acknowledgement alone", async () => {
        await checkout();
        await scan(CARD);
        await scan(ISBN);

        expect(await screen.findByRole("alert")).toHaveTextContent(
          "This copy is marked damaged.",
        );
        await userEvent
          .setup()
          .click(screen.getByRole("button", { name: "Lend it anyway" }));

        await screen.findByText("Out");
        expect(checkouts().map((call) => call.body)[1]).toEqual({
          scanned: ISBN,
          card_number: CARD,
          acknowledge_not_lendable: false,
          acknowledge_damaged: true,
          acknowledge_fees_due: false,
          acknowledge_limit: false,
          acknowledge_still_out: false,
        });
      });
    });

    describe("lending past a loan limit", () => {
      beforeEach(() => {
        api.on("/api/loans/desk/checkout", (_url, init) =>
          JSON.parse(String(init.body)).acknowledge_limit
            ? { body: { outcome: "done", copies: [copy({ is_out: true })] } }
            : {
                status: 409,
                body: { detail: { message: "x", code: "loan_limit" } },
              },
        );
      });

      it("lends past the limit for an admin on the card still held", async () => {
        await checkout();
        await scan(CARD);
        await scan(ISBN);
        await userEvent
          .setup()
          .click(await screen.findByRole("button", { name: "Lend it anyway" }));

        await screen.findByText("Out");
        expect(checkouts().map((call) => call.body)).toEqual([
          {
            scanned: ISBN,
            card_number: CARD,
            acknowledge_not_lendable: false,
            acknowledge_damaged: false,
            acknowledge_fees_due: false,
            acknowledge_limit: false,
            acknowledge_still_out: false,
          },
          {
            scanned: ISBN,
            card_number: CARD,
            acknowledge_not_lendable: false,
            acknowledge_damaged: false,
            acknowledge_fees_due: false,
            acknowledge_limit: true,
            acknowledge_still_out: false,
          },
        ]);
      });

      it("offers an admin's station no lending past the limit", async () => {
        renderWithProviders(<DeskPage canCheckOut isAdmin atStation />);
        await userEvent
          .setup()
          .click(screen.getByRole("tab", { name: "Check out" }));
        await scan(CARD);
        await scan(ISBN);

        expect(await screen.findByRole("alert")).toHaveTextContent(
          "Ask an admin to lend past the loan limit.",
        );
        expect(
          screen.queryByRole("button", { name: "Lend it anyway" }),
        ).toBeNull();
      });

      it("offers no lending past the limit once the next patron's card is held", async () => {
        await checkout();
        await scan(CARD);
        await scan(ISBN);
        await screen.findByRole("button", { name: "Lend it anyway" });
        await scan(OTHER_CARD);

        expect(screen.getByText("Card ending 0005")).toBeInTheDocument();
        expect(
          screen.queryByRole("button", { name: "Lend it anyway" }),
        ).toBeNull();
      });

      it("tells a member to ask an admin and offers no lending anyway", async () => {
        // A member keeps the mode an admin chose when demoted mid session;
        // the server refuses a member's acknowledgement whatever is offered.
        const { rerender } = renderWithProviders(
          <DeskPage canCheckOut isAdmin />,
        );
        const user = userEvent.setup();
        await user.click(screen.getByRole("tab", { name: "Check out" }));
        rerender(<DeskPage canCheckOut isAdmin={false} />);
        await scan(CARD);
        await scan(ISBN);

        expect(await screen.findByRole("alert")).toHaveTextContent(
          "Ask an admin to lend past the loan limit.",
        );
        expect(
          screen.queryByRole("button", { name: "Lend it anyway" }),
        ).toBeNull();
      });
    });

    describe("lending a copy still out", () => {
      const RETURN_AND_LEND = "Return it and lend it now";

      it("returns and lends it once confirmed, with that acknowledgement alone", async () => {
        api.on("/api/loans/desk/checkout", (_url, init) =>
          JSON.parse(String(init.body)).acknowledge_still_out
            ? { body: { outcome: "done", copies: [copy({ is_out: true })] } }
            : {
                status: 409,
                body: { detail: { message: "x", code: "already_out" } },
              },
        );
        await checkout();
        await scan(CARD);
        await scan(ISBN);
        await userEvent
          .setup()
          .click(await screen.findByRole("button", { name: RETURN_AND_LEND }));

        await screen.findByText("Out");
        expect(checkouts().map((call) => call.body)[1]).toEqual({
          scanned: ISBN,
          card_number: CARD,
          acknowledge_not_lendable: false,
          acknowledge_damaged: false,
          acknowledge_fees_due: false,
          acknowledge_limit: false,
          acknowledge_still_out: true,
        });
      });

      it("offers a station no return of a copy still out", async () => {
        refuseStillOut("already_out");
        renderWithProviders(<DeskPage canCheckOut isAdmin atStation />);
        await userEvent
          .setup()
          .click(screen.getByRole("tab", { name: "Check out" }));
        await scan(CARD);
        await scan(ISBN);

        expect(await screen.findByRole("alert")).toHaveTextContent(
          "This copy is still on loan.",
        );
        expect(
          screen.queryByRole("button", { name: RETURN_AND_LEND }),
        ).toBeNull();
      });

      it("offers it once: refused again still out, it is not offered a second time", async () => {
        refuseStillOut("already_out");
        await checkout();
        await scan(CARD);
        await scan(ISBN);
        await userEvent
          .setup()
          .click(await screen.findByRole("button", { name: RETURN_AND_LEND }));

        await waitFor(() => expect(checkouts()).toHaveLength(2));
        expect(await screen.findByRole("alert")).toHaveTextContent(
          "This copy is still on loan.",
        );
        expect(
          screen.queryByRole("button", { name: RETURN_AND_LEND }),
        ).toBeNull();
      });

      it("says to return it where another reader waits for it", async () => {
        refuseStillOut("held_for_another");
        await checkout();
        await scan(CARD);
        await scan(ISBN);
        await userEvent
          .setup()
          .click(await screen.findByRole("button", { name: RETURN_AND_LEND }));

        expect(
          await screen.findByText(
            "Another reader is waiting for this copy. Return it, and it is put aside for them.",
          ),
        ).toBeInTheDocument();
      });

      it("offers no return of a copy still out in Used here", async () => {
        stubLibraryMode(true);
        api.on("/api/loans/desk/use", {
          status: 409,
          body: { detail: { message: "x", code: "already_out" } },
        });
        renderWithProviders(<DeskPage canCheckOut isAdmin />);
        await userEvent
          .setup()
          .click(await screen.findByRole("tab", { name: "Used here" }));
        await scan(ISBN);

        expect(await screen.findByRole("alert")).toHaveTextContent(
          "This copy is still on loan.",
        );
        expect(
          screen.queryByRole("button", { name: RETURN_AND_LEND }),
        ).toBeNull();
      });
    });
  });
});

const payments = () =>
  api.calls.filter((call) => call.url.includes("/payments"));
const cardReads = () =>
  api.calls.filter((call) => call.url.includes("/desk/card"));

/**
 * Holds `CARD` at a member's desk: check out and the fee panel are every
 * member's in library mode (Q231), so these tests drive them as no admin.
 */
async function holdCard(locale: Locale = Locale.en) {
  const english = locale === Locale.en;
  renderWithProviders(<DeskPage canCheckOut isAdmin={false} />, { locale });
  const user = userEvent.setup();
  await user.click(
    screen.getByRole("tab", { name: english ? "Check out" : "Ausleihen" }),
  );
  await user.type(
    screen.getByLabelText(
      english ? "Accession number or ISBN" : "Zugangsnummer oder ISBN",
    ),
    `${CARD}{Enter}`,
  );
  return user;
}

/** Opens Declare lost as an admin and scans the ISBN, which asks first. */
async function declaring(locale: Locale = Locale.en) {
  renderWithProviders(<DeskPage canCheckOut={false} isAdmin />, { locale });
  const user = userEvent.setup();
  await user.click(
    screen.getByRole("tab", {
      name: locale === Locale.de ? "Als verloren melden" : "Declare lost",
    }),
  );
  const field = screen.getByLabelText(
    locale === Locale.de
      ? "Zugangsnummer oder ISBN"
      : "Accession number or ISBN",
  );
  await user.type(field, `${ISBN}{Enter}`);
  return user;
}

const confirmIn = (dialog: HTMLElement) =>
  within(dialog).getByRole("button", { name: "Declare lost" });

describe("declaring a copy's loan lost at the desk", () => {
  const LOST = "/api/loans/desk/lost";

  it("offers Declare lost to an admin", () => {
    renderWithProviders(<DeskPage canCheckOut={false} isAdmin />);

    expect(
      screen.getByRole("tab", { name: "Declare lost" }),
    ).toBeInTheDocument();
  });

  it("offers Declare lost at a station", () => {
    renderWithProviders(<DeskPage canCheckOut={false} atStation />);

    expect(
      screen.getByRole("tab", { name: "Declare lost" }),
    ).toBeInTheDocument();
  });

  it("offers a member no Declare lost", () => {
    renderWithProviders(<DeskPage canCheckOut={false} />);

    expect(screen.queryByRole("tab", { name: "Declare lost" })).toBeNull();
  });

  it("asks before declaring, and Cancel sends nothing", async () => {
    const user = await declaring();

    const dialog = screen.getByRole("dialog", {
      name: `Declare the loan on ${ISBN} lost?`,
    });
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.lastCall(LOST)).toBeUndefined();
  });

  it("declares the scanned code once the question is confirmed", async () => {
    api.on(LOST, { body: { outcome: "done", copies: [copy()] } });
    const user = await declaring();

    await user.click(confirmIn(screen.getByRole("dialog")));

    expect(await screen.findByText("Done.")).toBeInTheDocument();
    expect(api.lastCall(LOST, "POST")?.body).toEqual({ scanned: ISBN });
  });

  it("keeps the copy asked about when the camera reads another under the question", async () => {
    // A neighbouring label in view must not replace the copy the question
    // names, or Confirm would declare that one and charge its patron.
    api.on(LOST, { body: { outcome: "done", copies: [copy()] } });
    renderWithProviders(<DeskPage canCheckOut={false} isAdmin />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Declare lost" }));
    await user.click(screen.getByRole("button", { name: "Use the camera" }));
    await waitFor(() => expect(decodeFromStream).toHaveBeenCalled());
    act(() => emitBarcode(ISBN));
    const dialog = await screen.findByRole("dialog", {
      name: `Declare the loan on ${ISBN} lost?`,
    });

    act(() => emitBarcode(OTHER_ISBN));
    await user.click(confirmIn(dialog));

    expect(await screen.findByText("Done.")).toBeInTheDocument();
    expect(api.lastCall(LOST, "POST")?.body).toEqual({ scanned: ISBN });
  });

  it("sends a copy picked from those the scan names without asking again", async () => {
    api.on(LOST, {
      body: {
        outcome: "choose",
        copies: [copy({ is_out: true }), copy({ book_id: 2, is_out: true })],
      },
    });
    const user = await declaring();
    await user.click(confirmIn(screen.getByRole("dialog")));
    const picks = await screen.findAllByRole("button", { name: "This one" });
    await user.click(picks[1]!);

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.lastCall(LOST, "POST")?.body).toEqual({ book_id: 2 });
  });

  it("words a declare refused for a copy not out", async () => {
    api.on(LOST, {
      status: 409,
      body: { detail: { message: "x", code: "not_out" } },
    });
    const user = await declaring();

    await user.click(confirmIn(screen.getByRole("dialog")));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This copy is not out.",
    );
  });

  it("asks in German", async () => {
    await declaring(Locale.de);

    expect(
      screen.getByRole("dialog", {
        name: `Die Ausleihe von ${ISBN} als verloren melden?`,
      }),
    ).toHaveTextContent(
      /Die Ausleihe dieses Exemplars wird als verloren geschlossen/,
    );
  });
});

describe("a card owing fees", () => {
  const PATRON = 7;
  const BILL = {
    currency: "EUR",
    currency_exponent: 2,
    owed_minor: 1250,
    fees: [],
    receipts: [],
    refunds: [],
  };

  beforeEach(() => {
    api.on("/api/loans/desk/card", {
      body: { patron_id: PATRON, fees_due: true },
    });
    api.on(`/api/patrons/${PATRON}/fees`, { body: BILL }, "GET");
  });

  it("marks the card with no amount and no name", async () => {
    await holdCard();

    const mark = await screen.findByText("Fees due");
    const status = mark.closest("[role=status]")!;
    expect(status.textContent).not.toMatch(/\d/);
    expect(cardReads().map((call) => call.body)).toEqual([
      { card_number: CARD },
    ]);
    expect(api.calls.some((call) => call.url.includes("/fees"))).toBe(false);
  });

  it("shows no mark for a card owing nothing", async () => {
    api.on("/api/loans/desk/card", {
      body: { patron_id: PATRON, fees_due: false },
    });
    await holdCard();
    await waitFor(() => expect(cardReads()).toHaveLength(1));

    expect(screen.queryByText("Fees due")).toBeNull();
  });

  it("marks the card in German", async () => {
    await holdCard(Locale.de);

    expect(await screen.findByText("Gebühren offen")).toBeInTheDocument();
  });

  it("lends anyway by resending once with the fees acknowledged", async () => {
    api.on("/api/loans/desk/checkout", (_url, init) =>
      JSON.parse(String(init.body)).acknowledge_fees_due
        ? { body: { outcome: "done", copies: [copy({ is_out: true })] } }
        : { status: 409, body: { detail: { message: "x", code: "fees_due" } } },
    );
    const user = await holdCard();
    await scan(ISBN);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This card owes fees at the library's limit.",
    );
    await user.click(screen.getByRole("button", { name: "Lend it anyway" }));

    await screen.findByText("Out");
    expect(checkouts().map((call) => call.body)).toEqual([
      {
        scanned: ISBN,
        card_number: CARD,
        acknowledge_not_lendable: false,
        acknowledge_damaged: false,
        acknowledge_fees_due: false,
        acknowledge_limit: false,
        acknowledge_still_out: false,
      },
      {
        scanned: ISBN,
        card_number: CARD,
        acknowledge_not_lendable: false,
        acknowledge_damaged: false,
        acknowledge_fees_due: true,
        acknowledge_limit: false,
        acknowledge_still_out: false,
      },
    ]);
  });

  it("drops the mark when the card is replaced by one whose read fails", async () => {
    api.on("/api/loans/desk/card", (_url, init) =>
      JSON.parse(String(init.body)).card_number === CARD
        ? { body: { patron_id: PATRON, fees_due: true } }
        : { status: 404, body: { detail: "No such card" } },
    );
    await holdCard();
    await screen.findByText("Fees due");
    await scan(OTHER_CARD);

    await waitFor(() => expect(cardReads()).toHaveLength(2));
    await waitFor(() => expect(screen.queryByText("Fees due")).toBeNull());
  });

  it("words a bill that could not be read as such, not as a failed payment", async () => {
    api.on(`/api/patrons/${PATRON}/fees`, { status: 500, body: {} }, "GET");
    const user = await holdCard();
    await user.click(await screen.findByRole("button", { name: "Pay fees" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The bill could not be read.",
    );
  });

  it("shows the amount in the panel, and Cancel sends nothing", async () => {
    const user = await holdCard();
    await user.click(await screen.findByRole("button", { name: "Pay fees" }));

    expect(await screen.findByText(/Owed: EUR.12\.50/)).toBeInTheDocument();
    expect(screen.getByLabelText("Amount paid")).toHaveValue("12.50");
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("region", { name: "Payment" })).toBeNull();
    expect(payments()).toHaveLength(0);
  });

  it("takes one payment with its key and reads the card again", async () => {
    api.on(
      `/api/patrons/${PATRON}/payments`,
      { status: 201, body: {} },
      "POST",
    );
    const user = await holdCard();
    await user.click(await screen.findByRole("button", { name: "Pay fees" }));
    const amount = await screen.findByLabelText("Amount paid");
    await user.clear(amount);
    await user.type(amount, "5,00");
    await user.selectOptions(screen.getByLabelText("Paid by"), "card");
    await user.click(screen.getByRole("button", { name: "Take payment" }));

    await waitFor(() => expect(cardReads()).toHaveLength(2));
    expect(payments()).toHaveLength(1);
    expect(payments()[0]!.body).toEqual({
      total_minor: 500,
      method: "card",
      request_key: expect.stringMatching(
        /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
      ),
    });
  });

  it("refuses an amount finer than the currency and sends nothing", async () => {
    const user = await holdCard();
    await user.click(await screen.findByRole("button", { name: "Pay fees" }));
    const amount = await screen.findByLabelText("Amount paid");
    await user.clear(amount);
    await user.type(amount, "1.005");
    await user.click(screen.getByRole("button", { name: "Take payment" }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Type an amount above zero",
    );
    expect(payments()).toHaveLength(0);
  });
});

function stubLibraryMode(libraryMode: boolean) {
  api.on("/api/settings/features", {
    body: {
      google_books_ready: false,
      goodreads_lookup_enabled: false,
      default_locale: "en",
      library_mode: libraryMode,
    },
  });
}

describe("the way to the fetch inbox", () => {
  it("says how many copies and titles to fill wait in library mode", async () => {
    stubLibraryMode(true);
    api.on("/api/pickups/counts", {
      body: { to_fetch: 2, on_the_counter: 4, to_put_back: 1, to_fill: 2 },
    });
    renderWithProviders(<DeskPage canCheckOut={false} />);

    expect(
      await screen.findByRole("link", { name: "Pickups: 5 waiting" }),
    ).toHaveAttribute("href", "/desk/pickups");
  });

  it("leads a joined station to its own inbox route", async () => {
    stubLibraryMode(true);
    api.on("/api/pickups/counts", {
      body: { to_fetch: 0, on_the_counter: 0, to_put_back: 0, to_fill: 0 },
    });
    renderWithProviders(<DeskPage canCheckOut={false} atStation />);

    expect(
      await screen.findByRole("link", { name: "Pickups" }),
    ).toHaveAttribute("href", "/pickups");
  });

  it("offers a household no fetch inbox", async () => {
    stubLibraryMode(false);
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await waitFor(() =>
      expect(
        api.calls.some((call) => call.url.includes("/api/settings/features")),
      ).toBe(true),
    );

    expect(screen.queryByRole("link", { name: /Pickups/ })).toBeNull();
    expect(
      api.calls.some((call) => call.url.includes("/api/pickups/counts")),
    ).toBe(false);
  });
});

describe("recording a use in the building at the desk", () => {
  const USE = "/api/loans/desk/use";

  it("sends a scan in Used here and says the use was recorded", async () => {
    stubLibraryMode(true);
    api.on(USE, { body: { outcome: "used", copies: [copy()] } });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await userEvent
      .setup()
      .click(await screen.findByRole("tab", { name: "Used here" }));
    await scan(ISBN);

    expect(
      await screen.findByText("Use recorded. The copy goes back on its shelf."),
    ).toBeInTheDocument();
    expect(api.lastCall(USE, "POST")?.body).toEqual({ scanned: ISBN });
  });

  it("offers a household no Used here", async () => {
    stubLibraryMode(false);
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await waitFor(() =>
      expect(
        api.calls.some((call) => call.url.includes("/api/settings/features")),
      ).toBe(true),
    );

    expect(screen.queryByRole("tab", { name: "Used here" })).toBeNull();
  });
});

describe("holding a patron by a code off their record", () => {
  const SPEND = "/api/loans/desk/hold";
  const HELD = "/api/loans/desk/held";
  const CODE = "HOLD0123456789ABCDEFGHJK";
  const HOLDING = /^Holding the patron from their record until/;
  const FEE = {
    fee_id: 41,
    patron_id: 7,
    amount_minor: 250,
    owed_minor: 750,
    currency: "EUR",
  };

  function spends() {
    api.on(SPEND, {
      body: { hold: "the-hold", expires_at: "2026-12-11T10:10:00Z" },
    });
  }

  function answers(body: object) {
    api.on(HELD, { body });
  }

  async function held() {
    spends();
    renderWithProviders(<DeskPage canCheckOut />);
    await scan(CODE);
    await screen.findByText(HOLDING);
  }

  it("spends a code read at the desk and sends each copy then for the patron held", async () => {
    answers({ outcome: "lent", copies: [copy({ is_out: true })] });
    await held();
    await scan(ISBN);

    expect(await screen.findByText("Lent.")).toBeInTheDocument();
    expect(api.lastCall(SPEND, "POST")?.body).toEqual({ code: CODE });
    expect(api.lastCall(HELD, "POST")?.body).toEqual({
      scanned: ISBN,
      hold: "the-hold",
    });
    expect(checkouts()).toHaveLength(0);
  });

  it("hides the due date at check out while a hold is open, since a held scan lends on the terms", async () => {
    spends();
    await checkout();
    await scan(CODE);
    await screen.findByText(HOLDING);

    expect(
      screen.queryByLabelText("Due date, if not the usual one"),
    ).not.toBeInTheDocument();
  });

  it("says so where the code was used, ran out or never was", async () => {
    api.on(SPEND, { status: 404, body: { detail: "No such code." } });
    renderWithProviders(<DeskPage canCheckOut />);
    await scan(CODE);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This code was used, has run out, or was never made.",
    );
  });

  it("does not spend the code again when the camera reads it again", async () => {
    await held();
    await scan(CODE);

    const spent = api.calls.filter((call) => call.url.endsWith(SPEND));
    expect(spent).toHaveLength(1);
    expect(screen.getByText(HOLDING)).toBeInTheDocument();
  });

  /**
   * `held` on a clock faked before the hold's timer starts, so moving it
   * reaches that timer. The spend is awaited with `vi.waitFor`, which moves
   * the fake clock 50 ms a poll: far inside a minute.
   */
  async function heldOnAFakeClock() {
    spends();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    renderWithProviders(<DeskPage canCheckOut />);
    wedge(CODE);
    await vi.waitFor(() => expect(screen.getByText(HOLDING)).toBeTruthy());
  }

  it("lets go after ten minutes with no scan", async () => {
    try {
      await heldOnAFakeClock();
      minutesPass(10);
      expect(screen.queryByText(HOLDING)).toBeNull();
      expect(screen.getByRole("alert")).toHaveTextContent(
        "The hold has ended.",
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps the hold ten minutes from a scan at minute nine", async () => {
    answers({ outcome: "lent", copies: [copy({ is_out: true })] });
    try {
      await heldOnAFakeClock();
      minutesPass(9);
      wedge(ISBN);
      minutesPass(9.9);
      expect(screen.getByText(HOLDING)).toBeInTheDocument();
      minutesPass(0.1);
      expect(screen.queryByText(HOLDING)).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("lets go when the server says the hold has ended", async () => {
    api.on(HELD, {
      status: 409,
      body: { detail: { message: "Over.", code: "hold_ended" } },
    });
    await held();
    await scan(ISBN);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The hold has ended.",
    );
    expect(screen.queryByText(HOLDING)).toBeNull();
  });

  it("lets go on Let go and serves the desk's own mode again", async () => {
    await held();
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Let go" }));
    await scan(ISBN);

    expect(screen.queryByText(HOLDING)).toBeNull();
    await waitFor(() =>
      expect(api.calls.some((call) => call.url.includes("/desk/return"))).toBe(
        true,
      ),
    );
    expect(api.calls.filter((call) => call.url.endsWith(HELD))).toHaveLength(0);
  });

  it("pops up the fee a held return charged where the server sent one", async () => {
    answers({ outcome: "returned", copies: [copy()], fee: FEE });
    await held();
    await scan(ISBN);

    const popup = await screen.findByRole("dialog", { name: "Fee charged" });
    expect(popup).toHaveTextContent("This return charged");
    expect(screen.getByText("Returned.")).toBeInTheDocument();
  });

  it("shows no amount where the server sent no fee, as to a station", async () => {
    answers({ outcome: "returned", copies: [copy()], fee: null });
    await held();
    await scan(ISBN);

    expect(await screen.findByText("Returned.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("collects the fee to that fee alone", async () => {
    answers({ outcome: "returned", copies: [copy()], fee: FEE });
    api.on("/api/patrons/7/payments", { body: {} });
    await held();
    await scan(ISBN);
    const popup = await screen.findByRole("dialog", { name: "Fee charged" });

    await userEvent
      .setup()
      .click(within(popup).getByRole("button", { name: "Collected now" }));

    await waitFor(() =>
      expect(api.lastCall("/api/patrons/7/payments", "POST")?.body).toEqual(
        expect.objectContaining({
          total_minor: 250,
          method: "cash",
          fee_ids: [41],
        }),
      ),
    );
  });

  it("lets go of a card held before the code, so Let go lends the next copy to nobody", async () => {
    spends();
    await checkout();
    await scan(CARD);
    await scan(CODE);
    await screen.findByText(HOLDING);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Let go" }));
    await scan(ISBN);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Scan the card first.",
    );
    expect(checkouts()).toHaveLength(0);
  });

  /** One check out lent on `card`, and nothing sent on a hold. */
  function lentOnlyOn(card: string) {
    expect(checkouts().map((call) => call.body)).toEqual([
      expect.objectContaining({ scanned: ISBN, card_number: card }),
    ]);
    expect(api.calls.filter((call) => call.url.endsWith(HELD))).toHaveLength(0);
    expect(screen.queryByText(HOLDING)).toBeNull();
  }

  it("lends on a card typed under a hold, never on the patron held", async () => {
    api.on("/api/loans/desk/checkout", {
      body: { outcome: "done", copies: [copy({ is_out: true })] },
    });
    spends();
    await checkout();
    await scan(CODE);
    await screen.findByText(HOLDING);
    await userEvent.setup().type(screen.getByLabelText("Library card"), CARD);
    await scan(ISBN);

    expect(await screen.findByText("Out")).toBeInTheDocument();
    lentOnlyOn(CARD);
  });

  it("lends on a card scanned while the code is being spent, never on the patron it holds", async () => {
    api.on("/api/loans/desk/checkout", {
      body: { outcome: "done", copies: [copy({ is_out: true })] },
    });
    let answer: () => void = nothing;
    api.on(
      SPEND,
      () =>
        new Promise((resolve) => {
          answer = () =>
            resolve({
              body: { hold: "the-hold", expires_at: "2026-12-11T10:10:00Z" },
            });
        }),
    );
    await checkout();
    await scan(CODE);
    await scan(CARD);
    answer();
    // Typing the copy's code yields to the clock on every key, so the
    // spend's answer is read before the copy is sent.
    await scan(ISBN);

    expect(await screen.findByText("Out")).toBeInTheDocument();
    lentOnlyOn(CARD);
  });

  it("lets go when another mode is chosen, and serves that mode", async () => {
    api.on("/api/loans/desk/renew", {
      body: { outcome: "done", copies: [copy()] },
    });
    await held();
    await userEvent.setup().click(screen.getByRole("tab", { name: "Renew" }));
    await scan(ISBN);

    expect(await screen.findByText("Done.")).toBeInTheDocument();
    expect(screen.queryByText(HOLDING)).toBeNull();
    expect(api.calls.filter((call) => call.url.endsWith(HELD))).toHaveLength(0);
  });

  it("keeps a hold taken after Let go when the last hold's scan is refused late", async () => {
    let refuse: () => void = nothing;
    api.on(
      HELD,
      () =>
        new Promise((resolve) => {
          refuse = () =>
            resolve({
              status: 409,
              body: { detail: { message: "Over.", code: "hold_ended" } },
            });
        }),
    );
    await held();
    await scan(ISBN);
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Let go" }));
    api.on(SPEND, {
      body: { hold: "the-next-hold", expires_at: "2026-12-11T10:20:00Z" },
    });
    await scan("HOLD9876543210ZYXWVTSRQP");
    await screen.findByText(HOLDING);
    refuse();
    answers({ outcome: "lent", copies: [copy({ is_out: true })] });
    // The next scan's answer is the sign the late refusal was read before it.
    await scan(OTHER_ISBN);

    expect(await screen.findByText("Lent.")).toBeInTheDocument();
    expect(screen.getByText(HOLDING)).toBeInTheDocument();
  });
});

describe("book drop mode (ticket 852)", () => {
  const BOOK_DROP = "Book drop: date returns to an earlier day";

  beforeEach(() => {
    api.on("/api/loans/desk/book-drop", {
      body: { day: "2026-03-07", earliest: "2026-03-03", today: "2026-03-10" },
    });
    api.on("/api/loans/desk/return", {
      body: { outcome: "done", copies: [copy()] },
    });
  });

  async function turnOn() {
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await userEvent.setup().click(screen.getByLabelText(BOOK_DROP));
    return screen.findByLabelText("Returned on");
  }

  it("dates every return to the last open day", async () => {
    expect(await turnOn()).toHaveValue("2026-03-07");
    await scan(ISBN);

    await screen.findByText("Done.");
    expect(api.lastCall("/api/loans/desk/return", "POST")?.body).toEqual({
      scanned: ISBN,
      returned_on: "2026-03-07",
    });
  });

  it("dates a return to the day picked, within the last week", async () => {
    const day = await turnOn();
    expect(day).toHaveAttribute("min", "2026-03-03");
    expect(day).toHaveAttribute("max", "2026-03-10");
    fireEvent.change(day, { target: { value: "2026-03-09" } });
    await scan(ISBN);

    await screen.findByText("Done.");
    expect(api.lastCall("/api/loans/desk/return", "POST")?.body).toEqual({
      scanned: ISBN,
      returned_on: "2026-03-09",
    });
  });

  it("stays on across a change of mode", async () => {
    await turnOn();
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Renew" }));
    await user.click(screen.getByRole("tab", { name: "Return" }));
    await scan(ISBN);

    await screen.findByText("Done.");
    expect(api.lastCall("/api/loans/desk/return", "POST")?.body).toEqual({
      scanned: ISBN,
      returned_on: "2026-03-07",
    });
  });

  it("dates returns now again once turned off", async () => {
    await turnOn();
    await userEvent.setup().click(screen.getByLabelText(BOOK_DROP));
    await scan(ISBN);

    await screen.findByText("Done.");
    expect(api.lastCall("/api/loans/desk/return", "POST")?.body).toEqual({
      scanned: ISBN,
    });
  });

  it("words the refusal of a day outside the last week", async () => {
    api.on("/api/loans/desk/return", {
      status: 422,
      body: {
        detail: [
          {
            type: "returned_on_out_of_range",
            loc: ["body", "returned_on"],
            msg: "A return is dated today or up to 7 days back.",
          },
        ],
      },
    });
    await turnOn();
    await scan(ISBN);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A return can be dated today or up to 7 days back.",
    );
  });

  it("refuses a return scanned before the day has arrived, sending nothing", async () => {
    api.on("/api/loans/desk/book-drop", () => new Promise(() => {}));
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await userEvent.setup().click(screen.getByLabelText(BOOK_DROP));
    await scan(ISBN);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The book drop day is still loading.",
    );
    expect(api.lastCall("/api/loans/desk/return", "POST")).toBeUndefined();
  });

  it("shows the switch off and returns now when the day cannot be read", async () => {
    api.on("/api/loans/desk/book-drop", { status: 500, body: {} });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await userEvent.setup().click(screen.getByLabelText(BOOK_DROP));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The book drop day could not be read, so returns are dated now.",
    );
    expect(screen.getByLabelText(BOOK_DROP)).not.toBeChecked();
    await scan(ISBN);
    await screen.findByText("Done.");
    expect(api.lastCall("/api/loans/desk/return", "POST")?.body).toEqual({
      scanned: ISBN,
    });
  });

  it("keeps book drop off when the network comes back after a failed read", async () => {
    api.on("/api/loans/desk/book-drop", { status: 500, body: {} });
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await userEvent.setup().click(screen.getByLabelText(BOOK_DROP));
    await screen.findByRole("alert");
    api.on("/api/loans/desk/book-drop", {
      body: { day: "2026-03-07", earliest: "2026-03-03", today: "2026-03-10" },
    });
    try {
      act(() => {
        onlineManager.setOnline(false);
        onlineManager.setOnline(true);
      });
      await act(async () => {});
      await scan(ISBN);
      await screen.findByText("Done.");

      expect(screen.getByLabelText(BOOK_DROP)).not.toBeChecked();
      expect(api.lastCall("/api/loans/desk/return", "POST")?.body).toEqual({
        scanned: ISBN,
      });
    } finally {
      onlineManager.setOnline(true);
    }
  });

  it("asks the server nothing while it is off", async () => {
    renderWithProviders(<DeskPage canCheckOut={false} />);
    await scan(ISBN);

    await screen.findByText("Done.");
    expect(
      api.calls.filter((call) => call.url.includes("/desk/book-drop")),
    ).toEqual([]);
  });
});
