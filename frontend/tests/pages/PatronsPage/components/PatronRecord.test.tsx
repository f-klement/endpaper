/** Tests for src/pages/PatronsPage/components/PatronRecord.tsx: the staff record of one patron. */

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  FeeKind,
  Locale,
  type PatronRecordOut,
  type RecordLoanOut,
} from "../../../../src/api/generated/model";
import { hourMinute, numericDate } from "../../../../src/lib/date";
import { stationPreference } from "../../../../src/lib/station";
import PatronRecord from "../../../../src/pages/PatronsPage/components/PatronRecord";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";
import { EUR_SETTINGS } from "../../SettingsPage/LibrarySettingsPage/feesHarness";

/** The record alone: a string would match the export below it as well. */
const RECORD = /\/api\/patron-records\/7$/;
const EXPORT = "/api/patron-records/7/export";
const SCAN_FIELD = "Scan a copy or a library card";
const RENEWAL = "/api/patron-records/7/renewal";

let api: MockApi;

/** Who reads, and in which language. */
interface Shown {
  isAdmin?: boolean;
  locale?: Locale;
}

beforeEach(() => {
  api = mockApi();
});

function loan(overrides: Partial<RecordLoanOut> = {}): RecordLoanOut {
  return {
    id: 1,
    book_id: 11,
    title: "Dune",
    loaned_at: "2026-11-01T10:00:00Z",
    due_at: "2026-11-22T10:00:00Z",
    returned_at: null,
    overdue: false,
    ...overrides,
  };
}

function record(overrides: Partial<PatronRecordOut> = {}): PatronRecordOut {
  return {
    id: 7,
    surname: "Lovelace",
    given_names: "Ada",
    card_last_four: "1001",
    expires_on: "2099-12-31",
    renews_free: false,
    category: null,
    fee_exempt: null,
    has_account: false,
    open_loans: [],
    history: [],
    history_more: false,
    currency: null,
    owed_minor: 0,
    blocks_lending: false,
    open_fees: [],
    restriction: null,
    blocks: [],
    notes: [],
    refused_requests: [],
    paid_by_others: [],
    messages: [],
    messages_more: false,
    ...overrides,
  };
}

function openRecord(
  answer: PatronRecordOut,
  { isAdmin = false, locale = Locale.en }: Shown = {},
) {
  api.on(RECORD, { body: answer });
  return renderWithProviders(
    <PatronRecord
      patronId={7}
      name="Lovelace, Ada"
      isAdmin={isAdmin}
      onClose={() => {}}
    />,
    { locale },
  );
}

const section = (heading: string) =>
  screen.getByRole("heading", { name: heading }).closest("section")!;

describe("PatronRecord", () => {
  it("lists a request typed at a Lectern that filed nothing, with why", async () => {
    openRecord(
      record({
        refused_requests: [
          {
            title: "Momo",
            refusal: "already_requested",
            refused_at: "2026-11-10T10:00:00Z",
          },
        ],
      }),
    );

    await screen.findByText("Card ending 1001");
    const refused = section("Typed at a Lectern, not filed");
    expect(within(refused).getByText("Momo")).toBeInTheDocument();
    expect(
      within(refused).getByText(/the title was asked for already/),
    ).toBeInTheDocument();
  });

  it("draws no refused requests while there are none", async () => {
    openRecord(record());

    await screen.findByText("Card ending 1001");
    expect(
      screen.queryByRole("heading", { name: "Typed at a Lectern, not filed" }),
    ).toBeNull();
  });

  it("lists each mail sent by its name, its day and its time, and says when more are kept", async () => {
    openRecord(
      record({
        messages: [
          { kind: "due_soon", sent_at: "2026-11-12T19:45:00Z" },
          { kind: "contact_changed", sent_at: "2026-11-11T19:45:00Z" },
          { kind: "reset_code", sent_at: "2026-11-10T19:45:00Z" },
        ],
        messages_more: true,
      }),
    );

    await screen.findByText("Card ending 1001");
    const log = section("Mail sent to the patron");
    expect(
      within(log)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "11/12/2026 10:15 AM: Due back soon",
      "11/11/2026 10:15 AM: Contact details changed",
      "11/10/2026 10:15 AM: Password reset",
    ]);
    expect(
      within(log).getByText(
        "Only the latest 3 mails are listed. More are kept.",
      ),
    ).toBeInTheDocument();
  });

  it("shows the card's last four, the category and the account in words", async () => {
    openRecord(record({ category: "Child", has_account: true }));

    expect(await screen.findByText("Card ending 1001")).toBeInTheDocument();
    expect(screen.getByText("Category: Child")).toBeInTheDocument();
    expect(screen.getByText("Has an account of their own")).toBeInTheDocument();
  });

  it("marks a lapsed registration as expired in words", async () => {
    openRecord(record({ expires_on: "2001-02-03" }));

    expect(
      await screen.findByText(/^Registration expired on/),
    ).toBeInTheDocument();
  });

  it("links a book out and says an overdue loan is overdue in words", async () => {
    openRecord(record({ open_loans: [loan({ overdue: true })] }));

    await screen.findByText("Card ending 1001");
    const books = section("Books out");
    expect(within(books).getByRole("link", { name: "Dune" })).toHaveAttribute(
      "href",
      "/book/11",
    );
    expect(within(books).getByText("Overdue")).toBeInTheDocument();
  });

  it("gives a book out on a reading room loan the hour it is back by", async () => {
    const closing = "2026-11-22T16:00:00Z";
    openRecord(
      record({ open_loans: [loan({ due_at: closing, in_building: true })] }),
    );

    await screen.findByText("Card ending 1001");
    expect(
      within(section("Books out")).getByText(
        new RegExp(`Reading room, back by ${hourMinute(closing, Locale.en)}`),
      ),
    ).toBeInTheDocument();
    expect(
      within(section("Books out")).queryByText(/Due /),
    ).not.toBeInTheDocument();
  });

  it("dates a book out on any other loan", async () => {
    openRecord(record({ open_loans: [loan()] }));

    await screen.findByText("Card ending 1001");
    expect(within(section("Books out")).getByText(/Due /)).toBeInTheDocument();
    expect(
      within(section("Books out")).queryByText(/Reading room/),
    ).not.toBeInTheDocument();
  });

  it("names a copy the viewer may not see as one, unlinked", async () => {
    openRecord(record({ open_loans: [loan({ book_id: null, title: null })] }));

    expect(
      await screen.findByText("A copy you cannot see"),
    ).toBeInTheDocument();
    expect(within(section("Books out")).queryByRole("link")).toBeNull();
  });

  it("lists ended loans and says when more are kept than shown", async () => {
    openRecord(
      record({
        history: [loan({ returned_at: "2026-11-10T10:00:00Z" })],
        history_more: true,
      }),
    );

    await screen.findByText("Card ending 1001");
    expect(
      within(section("Ended loans")).getByText("Dune"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Only the latest 1 ended loans are listed. More are kept.",
      ),
    ).toBeInTheDocument();
  });

  it("says nothing of more when every returned loan is shown", async () => {
    openRecord(record({ history: [loan()] }));

    await screen.findByText("Card ending 1001");
    expect(screen.queryByText(/More are kept/)).toBeNull();
  });

  it("shows what is owed, each open fee, and that lending is blocked", async () => {
    openRecord(
      record({
        currency: "EUR",
        owed_minor: 450,
        blocks_lending: true,
        open_fees: [
          {
            id: 3,
            kind: FeeKind.overdue,
            owed_minor: 450,
            charged_at: "2026-11-20T10:00:00Z",
            title: "Dune",
          },
        ],
      }),
    );

    const fees = within(section(await headingOf("Fees")));
    expect(fees.getByText(/^Owed: EUR/)).toBeInTheDocument();
    expect(fees.getByText(/^Late return of Dune: EUR/)).toBeInTheDocument();
    expect(
      fees.getByText(
        "Owes enough that no further loan is allowed until something is paid.",
      ),
    ).toBeInTheDocument();
  });

  it("shows the block in force and each block with its reason under Blocks", async () => {
    openRecord(
      record({
        restriction: { kind: "manual", ends_on: null, message: null },
        blocks: [
          {
            id: 4,
            kind: "manual",
            reason: "Atlas came back with torn maps.",
            message: null,
            ends_on: null,
            holds: true,
            placed_at: "2026-12-01T10:00:00Z",
            placed_by: "Grace",
            lifted_at: null,
            lifted_by: null,
          },
        ],
      }),
    );

    const blocks = within(section(await headingOf("Blocks")));
    expect(
      blocks.getByText("Blocked from borrowing until lifted."),
    ).toBeInTheDocument();
    expect(
      blocks.getByText("Atlas came back with torn maps."),
    ).toBeInTheDocument();
    expect(blocks.getByRole("button", { name: "Lift" })).toBeInTheDocument();
  });

  it("names every kind of fee in its own words", async () => {
    // Keyed by every kind, so a new one fails typecheck until it is named here.
    const named: Record<FeeKind, string> = {
      [FeeKind.manual]: "Charge by hand",
      [FeeKind.overdue]: "Late return of Dune",
      [FeeKind.card_fee]: "Yearly card fee",
      [FeeKind.replacement]: "Replacement of Dune",
      [FeeKind.processing]: "Processing of Dune",
    };
    const kinds = Object.keys(named) as FeeKind[];
    openRecord(
      record({
        currency: "EUR",
        owed_minor: 100 * kinds.length,
        open_fees: kinds.map((kind, index) => ({
          id: index + 1,
          kind,
          owed_minor: 100,
          charged_at: "2026-11-20T10:00:00Z",
          title: "Dune",
        })),
      }),
    );

    const fees = within(section(await headingOf("Fees")));
    for (const label of Object.values(named)) {
      expect(fees.getByText(new RegExp(`^${label}: EUR`))).toBeInTheDocument();
    }
  });

  it("calls a late fee without a title a late return", async () => {
    openRecord(
      record({
        currency: "EUR",
        owed_minor: 100,
        open_fees: [
          {
            id: 1,
            kind: FeeKind.overdue,
            owed_minor: 100,
            charged_at: "2026-11-20T10:00:00Z",
            title: null,
          },
        ],
      }),
    );

    const fees = within(section(await headingOf("Fees")));
    expect(fees.getByText(/^Late return: EUR/)).toBeInTheDocument();
  });

  it("names a card fee as the yearly card fee", async () => {
    openRecord(
      record({
        currency: "EUR",
        owed_minor: 1000,
        open_fees: [
          {
            id: 4,
            kind: FeeKind.card_fee,
            owed_minor: 1000,
            charged_at: "2026-11-20T10:00:00Z",
            title: null,
          },
        ],
      }),
    );

    const fees = within(section(await headingOf("Fees")));
    expect(fees.getByText(/^Yearly card fee: EUR/)).toBeInTheDocument();
  });

  it("draws no fees where none was ever charged", async () => {
    openRecord(record());

    await screen.findByText("Card ending 1001");
    expect(screen.queryByRole("heading", { name: "Fees" })).toBeNull();
  });

  it("offers a member no export", async () => {
    openRecord(record());

    await screen.findByText("Card ending 1001");
    expect(
      screen.queryByRole("button", { name: "Export for an access request" }),
    ).toBeNull();
  });

  it("downloads the export for an admin", async () => {
    api.on(EXPORT, {
      body: { exported_at: "2026-11-30T10:00:00Z" },
      headers: {
        "content-type": "application/json",
        "content-disposition":
          'attachment; filename="endpaper-patron-7-2026-11-30.json"',
      },
    });
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:export");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});
    openRecord(record(), { isAdmin: true });

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Export for an access request",
      }),
    );

    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(api.lastCall(EXPORT, "GET")).toBeDefined();
  });

  it("shows the refusal when the export fails", async () => {
    api.on(EXPORT, { status: 500, body: { detail: "Broken" } });
    openRecord(record(), { isAdmin: true });

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Export for an access request",
      }),
    );

    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("shows the refusal when the record fails to load", async () => {
    api.on(RECORD, { status: 500, body: { detail: "Broken" } });
    renderWithProviders(
      <PatronRecord
        patronId={7}
        name="Lovelace, Ada"
        isAdmin={false}
        onClose={() => {}}
      />,
    );

    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("speaks of a copy not visible in German", async () => {
    openRecord(record({ open_loans: [loan({ book_id: null, title: null })] }), {
      locale: Locale.de,
    });

    expect(
      await screen.findByText("Ein nicht sichtbares Exemplar"),
    ).toBeInTheDocument();
  });
});

/** A heading's text once the record has drawn it. */
async function headingOf(name: string): Promise<string> {
  await screen.findByRole("heading", { name });
  return name;
}

describe("PatronRecord, a loan that went missing", () => {
  const OUT = "2026-11-01T10:00:00Z";
  const LOST = "2026-11-20T09:00:00Z";

  it("lists a loan declared lost as lost, never as back", async () => {
    openRecord(
      record({ history: [loan({ returned_at: LOST, lost_at: LOST })] }),
    );

    await screen.findByText("Card ending 1001");
    const history = section("Ended loans");
    expect(
      within(history).getByText(
        `Out ${numericDate(OUT, Locale.en)}, lost ${numericDate(LOST, Locale.en)}`,
      ),
    ).toBeInTheDocument();
    expect(within(history).getByText("Lost")).toBeInTheDocument();
    expect(within(history).queryByText(/, back /)).not.toBeInTheDocument();
  });

  it("lists a lost loan under no heading that says returned", async () => {
    openRecord(
      record({
        history: [loan({ returned_at: LOST, lost_at: LOST })],
        history_more: true,
      }),
    );

    await screen.findByText("Card ending 1001");
    expect(
      screen.queryByRole("heading", { name: /returned/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/returned loans/i)).not.toBeInTheDocument();
  });

  it("marks a book out that the borrower claims came back", async () => {
    openRecord(record({ open_loans: [loan({ claimed_returned_at: LOST })] }));

    expect(
      await screen.findByText(
        `Claimed returned ${numericDate(LOST, Locale.en)}`,
      ),
    ).toBeInTheDocument();
  });

  it("offers a member reading the record no loss verb", async () => {
    openRecord(record({ open_loans: [loan()] }));

    await screen.findByText("Card ending 1001");
    expect(
      screen.queryByRole("button", { name: "Declare lost" }),
    ).not.toBeInTheDocument();
  });

  it("reads the record again once an admin declares a loan lost", async () => {
    api.on("/api/loans/1/lost", { body: { id: 1, book_id: 11 } });
    openRecord(record({ open_loans: [loan()] }), { isAdmin: true });
    const user = userEvent.setup();

    await user.click(
      await screen.findByRole("button", { name: "Declare lost" }),
    );
    const before = api.calls.filter((call) => RECORD.test(call.url)).length;
    await user.click(
      within(
        screen.getByRole("dialog", { name: "Declare this loan lost?" }),
      ).getByRole("button", { name: "Declare lost" }),
    );

    await waitFor(() =>
      expect(
        api.calls.filter((call) => RECORD.test(call.url)).length,
      ).toBeGreaterThan(before),
    );
  });

  it("shows a declare refused in the record", async () => {
    api.on("/api/loans/1/lost", {
      status: 409,
      body: { detail: { message: "x", code: "not_out" } },
    });
    openRecord(record({ open_loans: [loan()] }), { isAdmin: true });
    const user = userEvent.setup();

    await user.click(
      await screen.findByRole("button", { name: "Declare lost" }),
    );
    await user.click(
      within(
        screen.getByRole("dialog", { name: "Declare this loan lost?" }),
      ).getByRole("button", { name: "Declare lost" }),
    );

    expect(
      await screen.findByText(
        "This loan is closed already, or its copy changed.",
      ),
    ).toBeInTheDocument();
  });

  it("sends an admin's day picked for an open loan, and reads the record again", async () => {
    api.on("/api/loans/1/due", { body: { id: 1, book_id: 11 } });
    openRecord(record({ open_loans: [loan()] }), { isAdmin: true });
    const user = userEvent.setup();

    await user.click(
      await screen.findByRole("button", { name: "Change due date" }),
    );
    fireEvent.change(screen.getByLabelText("New due date"), {
      target: { value: "2026-12-10" },
    });
    const before = api.calls.filter((call) => RECORD.test(call.url)).length;
    await user.click(
      within(screen.getByLabelText("New due date").closest("form")!).getByRole(
        "button",
        { name: "Save" },
      ),
    );

    await waitFor(() =>
      expect(
        api.calls.filter((call) => RECORD.test(call.url)).length,
      ).toBeGreaterThan(before),
    );
    expect(api.lastCall("/api/loans/1/due", "PUT")?.body).toEqual({
      due_at: new Date("2026-12-10T23:59:59").toISOString(),
    });
  });

  it("offers a member in a library no due date edit on a patron's loan", async () => {
    inALibrary();
    openRecord(record({ open_loans: [loan()] }));

    await screen.findByText("Card ending 1001");
    expect(
      screen.queryByRole("button", { name: "Change due date" }),
    ).not.toBeInTheDocument();
  });

  it("offers no due date edit on a loan claimed returned", async () => {
    openRecord(
      record({
        open_loans: [loan({ claimed_returned_at: "2026-11-20T09:00:00Z" })],
      }),
      { isAdmin: true },
    );

    await screen.findByText("Card ending 1001");
    expect(
      screen.queryByRole("button", { name: "Change due date" }),
    ).not.toBeInTheDocument();
  });

  it("words a due date edit refused past the hard due date", async () => {
    api.on("/api/loans/1/due", {
      status: 422,
      body: {
        detail: [
          { type: "past_hard_due_date", loc: ["body", "due_at"], msg: "x" },
        ],
      },
    });
    openRecord(record({ open_loans: [loan()] }), { isAdmin: true });
    const user = userEvent.setup();

    await user.click(
      await screen.findByRole("button", { name: "Change due date" }),
    );
    fireEvent.change(screen.getByLabelText("New due date"), {
      target: { value: "2027-06-01" },
    });
    await user.click(
      within(screen.getByLabelText("New due date").closest("form")!).getByRole(
        "button",
        { name: "Save" },
      ),
    );

    expect(
      await screen.findByText(
        "That date is before today or past the hard due date of the patron's category.",
      ),
    ).toBeInTheDocument();
  });

  it("offers no due date edit on a reading room loan", async () => {
    openRecord(record({ open_loans: [loan({ in_building: true })] }), {
      isAdmin: true,
    });

    await screen.findByText("Card ending 1001");
    expect(
      screen.queryByRole("button", { name: "Change due date" }),
    ).not.toBeInTheDocument();
  });

  it("offers an admin in a library the claim", async () => {
    inALibrary();
    openRecord(record({ open_loans: [loan()] }), { isAdmin: true });

    expect(
      await screen.findByRole("button", { name: "Claims returned" }),
    ).toBeInTheDocument();
  });

  it("offers an admin in a library the replacement to change when declaring", async () => {
    inALibrary();
    api.on("/api/loans/1/replacement", {
      body: { amount_minor: 900, processing_minor: null, source: "default" },
    });
    api.on("/api/fees/settings", { body: EUR_SETTINGS });
    openRecord(record({ open_loans: [loan()] }), { isAdmin: true });

    await screen.findByRole("button", { name: "Claims returned" });
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Declare lost" }));

    expect(await screen.findByLabelText("Replacement in EUR")).toHaveValue(
      "9.00",
    );
  });

  it("offers an admin at home no replacement to change", async () => {
    api.on("/api/loans/1/lost", { body: { id: 1, book_id: 11 } });
    openRecord(record({ open_loans: [loan()] }), { isAdmin: true });

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Declare lost" }));

    expect(
      screen.getByRole("dialog", { name: "Declare this loan lost?" }),
    ).toBeInTheDocument();
    expect(api.lastCall("/api/loans/1/replacement")).toBeUndefined();
  });

  it("opens the record of another card scanned on its desk", async () => {
    api.on(/\/api\/patron-records\/8$/, {
      body: record({ id: 8, surname: "Hopper", given_names: "Grace" }),
    });
    const switched = { outcome: "switch", copies: [], patron_id: 8 };
    api.on("/api/loans/desk/patrons/7", { body: switched }, "POST");
    openRecord(record(), { isAdmin: true });
    const field = await screen.findByRole("textbox", { name: SCAN_FIELD });

    await userEvent.setup().type(field, "C0004321{Enter}");

    expect(
      await screen.findByRole("dialog", {
        name: "Staff record: Hopper, Grace",
      }),
    ).toBeInTheDocument();
  });

  it("lists what other people paid at the desk under its own heading", async () => {
    openRecord(
      record({
        paid_by_others: [
          {
            currency: "EUR",
            currency_exponent: 2,
            amount_minor: 450,
            paid_at: "2026-12-01T10:00:00Z",
            payer_name: "Grace Hopper",
          },
        ],
      }),
    );

    await screen.findByText("Card ending 1001");
    const paid = section("Paid by others at the desk");
    expect(
      within(paid).getByText(/paid at the desk by Grace Hopper$/),
    ).toBeInTheDocument();
  });

  it("puts the pay view in place of the record, showing no loan, and comes back to it", async () => {
    inALibrary();
    api.on("/api/patrons/7/pay-for-another", {
      body: {
        currency: "EUR",
        currency_exponent: 2,
        owed_minor: 250,
        late_items: 1,
      },
    });
    openRecord(
      record({
        currency: "EUR",
        owed_minor: 250,
        open_loans: [loan({ overdue: true })],
      }),
    );
    const user = userEvent.setup();

    await user.click(
      await screen.findByRole("button", { name: "Pay for this patron" }),
    );

    expect(
      await screen.findByRole("dialog", { name: "Pay for this patron" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Late items: 1")).toBeInTheDocument();
    expect(screen.queryByText("Dune")).toBeNull();
    expect(screen.queryByText("Card ending 1001")).toBeNull();

    await user.click(
      screen.getByRole("button", { name: "Back to the record" }),
    );
    expect(await screen.findByText("Dune")).toBeInTheDocument();
  });

  it("offers no pay view at a joined station, which the server refuses it", async () => {
    inALibrary();
    stationPreference.write("Desk");
    openRecord(record({ currency: "EUR", owed_minor: 250 }));

    // The desk is drawn in library mode alone, so the mode has arrived.
    await screen.findByRole("textbox", { name: SCAN_FIELD });
    expect(
      screen.queryByRole("button", { name: "Pay for this patron" }),
    ).toBeNull();
  });

  it("offers no pay view outside a library", async () => {
    openRecord(record({ currency: "EUR", owed_minor: 250 }));

    await screen.findByText("Card ending 1001");
    expect(
      screen.queryByRole("button", { name: "Pay for this patron" }),
    ).toBeNull();
  });

  it("offers a member at home no desk on the record", async () => {
    openRecord(record());

    await screen.findByText("Card ending 1001");
    expect(screen.queryByRole("textbox", { name: SCAN_FIELD })).toBeNull();
  });
});

function inALibrary() {
  api.on("/api/settings/features", {
    body: {
      google_books_ready: false,
      goodreads_lookup_enabled: false,
      default_locale: "en",
      library_mode: true,
    },
  });
}

describe("PatronRecord, a registration renewed free", () => {
  it("renews from the end the record shows, for a member", async () => {
    api.on(RENEWAL, { body: record({ renews_free: true }) });
    openRecord(record({ renews_free: true }));

    fireEvent.click(
      await screen.findByRole("button", { name: "Renew for a year" }),
    );

    await waitFor(() =>
      expect(api.lastCall(RENEWAL, "POST")?.body).toEqual({
        expires_on: "2099-12-31",
      }),
    );
  });

  it("reads the record again once renewed", async () => {
    api.on(RENEWAL, { body: record({ renews_free: true }) });
    openRecord(record({ renews_free: true }));
    const button = await screen.findByRole("button", {
      name: "Renew for a year",
    });
    const before = api.calls.filter((call) => RECORD.test(call.url)).length;

    fireEvent.click(button);

    await waitFor(() =>
      expect(
        api.calls.filter((call) => RECORD.test(call.url)).length,
      ).toBeGreaterThan(before),
    );
  });

  it("offers no renewal where the card fee renews", async () => {
    openRecord(record({ renews_free: false }));

    await screen.findByText("Card ending 1001");
    expect(
      screen.queryByRole("button", { name: "Renew for a year" }),
    ).toBeNull();
  });

  it("says in words that another desk renewed first", async () => {
    api.on(RENEWAL, {
      status: 409,
      body: { detail: { message: "x", code: "registration_moved" } },
    });
    openRecord(record({ renews_free: true }));

    fireEvent.click(
      await screen.findByRole("button", { name: "Renew for a year" }),
    );

    expect(
      await screen.findByText(
        "The registration end changed meanwhile. The record now shows the new one.",
      ),
    ).toBeInTheDocument();
  });
});
