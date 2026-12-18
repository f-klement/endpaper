/** Tests for src/pages/PatronsPage: the staff page over the patron register. */

import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  Locale,
  type LabelStockOut,
  type PatronOut,
} from "../../../src/api/generated/model";
import PatronsPage from "../../../src/pages/PatronsPage";
import { DEBOUNCE_MS } from "../../../src/pages/components/SearchBar";
import {
  createTestQueryClient,
  expectRequest,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../utils";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
});

function makePatron(overrides: Partial<PatronOut> = {}): PatronOut {
  return {
    id: 7,
    card_number: "A-1001",
    surname: "Lovelace",
    given_names: "Ada",
    email: "ada@example.org",
    phone: null,
    street: "Hauptstraße",
    house_number: "3",
    postcode: "1010",
    city: "Wien",
    expires_on: "2099-12-31",
    enrolled_at: "2026-01-01T12:00:00Z",
    ...overrides,
  };
}

/**
 * Type a term and let the search box's debounce run out on a clock of the
 * step's own. Real timers are back before the request runs.
 */
function searchFor(term: string, name = "Search patrons") {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  try {
    fireEvent.change(screen.getByRole("searchbox", { name }), {
      target: { value: term },
    });
    act(() => {
      vi.advanceTimersByTime(DEBOUNCE_MS);
    });
  } finally {
    vi.useRealTimers();
  }
}

const SEARCH = "/api/patrons/search";

const patronRequests = () =>
  api.calls.filter((call) => call.url.includes("/api/patrons"));

/**
 * Save an edit whose answer carries `notice`, the server's `contact_notice`,
 * on a page in `locale`.
 */
async function saveAnEdit(notice: string | null, locale: Locale = Locale.en) {
  api.on(SEARCH, { body: [makePatron()] }, "POST");
  api.on(
    "/api/patrons/7",
    { body: { ...makePatron(), contact_notice: notice } },
    "PATCH",
  );
  renderWithProviders(<PatronsPage isAdmin />, { locale });
  const [edit, save, search] =
    locale === Locale.de
      ? ["Bearbeiten", "Speichern", "Benutzerkonto suchen"]
      : ["Edit", "Save", "Search patrons"];
  const user = userEvent.setup();
  searchFor("ada", search);
  await user.click(await screen.findByRole("button", { name: edit }));
  await user.click(screen.getByRole("button", { name: save }));
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: save }),
    ).not.toBeInTheDocument(),
  );
}

describe("PatronsPage", () => {
  it("asks for no patron before a term is typed", () => {
    renderWithProviders(<PatronsPage isAdmin />);

    expect(
      screen.getByText(
        "Search by name, email or card number to find a patron.",
      ),
    ).toBeInTheDocument();
    expect(patronRequests()).toEqual([]);
  });

  it("searches by the typed term and lists each match with its card and contact", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    renderWithProviders(<PatronsPage isAdmin />);

    searchFor("ada");

    await waitFor(() =>
      expect(
        api.calls.some((call) => call.url.includes("/api/settings/features")),
      ).toBe(true),
    );
    expect(await screen.findByText("Lovelace, Ada")).toBeInTheDocument();
    expect(screen.getByText("Card A-1001")).toBeInTheDocument();
    expect(screen.getByText("ada@example.org")).toBeInTheDocument();
    expect(screen.getByText("Hauptstraße 3, 1010 Wien")).toBeInTheDocument();
    expect(expectRequest(api, SEARCH, "POST").body).toEqual({
      q: "ada",
      limit: 50,
    });
  });

  it("lists the books a patron has out, each linked to its book", async () => {
    const loan = {
      id: 3,
      book_id: 42,
      title: "Dune",
      loaned_at: "2026-03-01T10:00:00Z",
      due_at: null,
    };
    api.on(SEARCH, { body: [makePatron({ open_loans: [loan] })] }, "POST");
    renderWithProviders(<PatronsPage isAdmin />);

    searchFor("ada");

    expect(await screen.findByRole("link", { name: "Dune" })).toHaveAttribute(
      "href",
      "/book/42",
    );
    expect(screen.getByText(/^Out since /)).toBeInTheDocument();
  });

  it("names which volume of a title the patron has out", async () => {
    const loan = {
      id: 3,
      book_id: 42,
      title: "Dune",
      volume: "Bd. 3",
      loaned_at: "2026-03-01T10:00:00Z",
      due_at: null,
    };
    api.on(SEARCH, { body: [makePatron({ open_loans: [loan] })] }, "POST");
    renderWithProviders(<PatronsPage isAdmin />);

    searchFor("ada");

    expect(await screen.findByText(/^Bd\. 3/)).toBeInTheDocument();
  });

  it("puts the term in no URL, where a request log would keep it", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    renderWithProviders(<PatronsPage isAdmin />);

    searchFor("ada");

    await screen.findByText("Lovelace, Ada");
    expect(patronRequests().map((call) => call.url)).toEqual([
      expect.not.stringContaining("ada"),
    ]);
  });

  it("says when no patron matches", async () => {
    api.on(SEARCH, { body: [] }, "POST");
    renderWithProviders(<PatronsPage isAdmin />);

    searchFor("zzz");

    expect(
      await screen.findByText("No patron matches that search."),
    ).toBeInTheDocument();
  });

  it("marks a lapsed registration as expired in words", async () => {
    api.on(
      SEARCH,
      {
        body: [
          makePatron({
            id: 1,
            surname: "Lapsed",
            given_names: null,
            expires_on: "2001-02-03",
          }),
          makePatron({
            id: 2,
            surname: "Current",
            given_names: null,
            expires_on: "2099-12-31",
          }),
        ],
      },
      "POST",
    );
    renderWithProviders(<PatronsPage isAdmin />);

    searchFor("la");

    const lapsed = (await screen.findByText("Lapsed")).closest("li")!;
    const current = screen.getByText("Current").closest("li")!;
    expect(
      within(lapsed).getByText(/^Registration expired on/),
    ).toBeInTheDocument();
    expect(within(current).queryByText(/expired/)).toBeNull();
    expect(within(current).getByText(/^Registered until/)).toBeInTheDocument();
  });

  it("says a card fee is due only where the server says so", async () => {
    api.on(
      SEARCH,
      {
        body: [
          makePatron({
            id: 1,
            surname: "Due",
            given_names: null,
            card_fee_due: true,
          }),
          makePatron({
            id: 2,
            surname: "Paid",
            given_names: null,
            card_fee_due: false,
          }),
          makePatron({
            id: 3,
            surname: "Household",
            given_names: null,
            card_fee_due: null,
          }),
        ],
      },
      "POST",
    );
    renderWithProviders(<PatronsPage isAdmin />);

    searchFor("pa");

    const due = (await screen.findByText("Due")).closest("li")!;
    expect(within(due).getByText("Card fee due")).toBeInTheDocument();
    for (const name of ["Paid", "Household"]) {
      const row = screen.getByText(name).closest("li")!;
      expect(within(row).queryByText("Card fee due")).toBeNull();
    }
  });

  it("shows the server's refusal in the form and keeps it open", async () => {
    api.on(
      "/api/patrons",
      {
        status: 409,
        body: { detail: "Another patron already carries this card number." },
      },
      "POST",
    );
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "New patron" }));
    await user.type(screen.getByLabelText("Surname"), "Lovelace");
    await user.type(screen.getByLabelText(/^Card number/), "A-1001");
    await user.click(screen.getByRole("button", { name: "Register" }));

    expect(
      await screen.findByText(
        "Another patron already carries this card number.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Surname")).toHaveValue("Lovelace");
  });

  it("sends an emptied field as null on an edit, so the record loses it", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    api.on("/api/patrons/7", { body: makePatron({ email: null }) }, "PATCH");
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();
    searchFor("ada");

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.clear(screen.getByLabelText("Email"));
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(expectRequest(api, "/api/patrons/7", "PATCH").body).toMatchObject({
      surname: "Lovelace",
      given_names: "Ada",
      card_number: "A-1001",
      email: null,
      city: "Wien",
      expires_on: "2099-12-31",
    });
  });

  it("opens the edit of a record with due soon mail off with that box unchecked", async () => {
    api.on(
      SEARCH,
      { body: [makePatron({ wants_due_soon_mail: false })] },
      "POST",
    );
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();
    searchFor("ada");

    await user.click(await screen.findByRole("button", { name: "Edit" }));

    expect(
      screen.getByRole("checkbox", { name: "A loan is due soon" }),
    ).not.toBeChecked();
    expect(
      screen.getByRole("checkbox", { name: "The registration ends soon" }),
    ).toBeChecked();
  });

  it("says the patron was mailed which contact details changed", async () => {
    await saveAnEdit("sent");

    expect(screen.getByRole("status")).toHaveTextContent(
      "was mailed which contact details changed, never the new details.",
    );
  });

  it("says no notice went where mail is not set up, the edit saved", async () => {
    await saveAnEdit("no_mail");

    expect(screen.getByRole("status")).toHaveTextContent(
      /^Saved\. No notice went to .*: mail is not set up\.Close$/,
    );
  });

  it("says no notice went where the record has no email address", async () => {
    await saveAnEdit("no_address");

    expect(screen.getByRole("status")).toHaveTextContent(
      "the record has no email address.",
    );
  });

  it("says in German that no notice went where the record has no email address", async () => {
    await saveAnEdit("no_address", Locale.de);

    expect(screen.getByRole("status")).toHaveTextContent(
      "Im Datensatz steht keine E-Mail-Adresse.",
    );
  });

  it("says nothing of a notice after an edit that changed no contact detail", async () => {
    await saveAnEdit(null);

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("deletes only after a confirmation saying what the erasure costs", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    api.on("/api/patrons/7", { status: 204 }, "DELETE");
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();
    searchFor("ada");

    await user.click(await screen.findByRole("button", { name: "Delete" }));

    const asked = String(confirm.mock.calls[0]?.[0]);
    expect(asked).toContain("Ada Lovelace");
    expect(asked).toContain("cannot be undone");
    expect(asked).toContain("keep the dates each book went out and came back");
    expect(asked).toContain(
      "A book still out with them stays recorded as out, with no borrower",
    );
    expect(api.lastCall("/api/patrons/7", "DELETE")).toBeDefined();
  });

  it("takes an erased patron off the list once the delete is done", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    api.on("/api/patrons/7", { status: 204 }, "DELETE");
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();
    searchFor("ada");
    const remove = await screen.findByRole("button", { name: "Delete" });
    // The search asked again after the erasure answers without them.
    api.on(SEARCH, { body: [] }, "POST");

    await user.click(remove);

    expect(
      await screen.findByText("No patron matches that search."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Lovelace, Ada")).toBeNull();
  });

  it("forgets the cached loans that named an erased patron", async () => {
    const loan = {
      id: 3,
      book_id: 42,
      title: "Dune",
      loaned_at: "2026-03-01T10:00:00Z",
      due_at: null,
    };
    api.on(SEARCH, { body: [makePatron({ open_loans: [loan] })] }, "POST");
    api.on("/api/patrons/7", { status: 204 }, "DELETE");
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const queryClient = createTestQueryClient();
    // Kept with no observer, which the test client would otherwise collect.
    for (const key of [["/api/books/42"], ["/api/loans"]]) {
      queryClient.setQueryDefaults(key, { gcTime: Infinity });
      queryClient.setQueryData(key, {});
    }
    renderWithProviders(<PatronsPage isAdmin />, { queryClient });
    const user = userEvent.setup();
    searchFor("ada");

    await user.click(await screen.findByRole("button", { name: "Delete" }));

    await waitFor(() => {
      expect(
        [["/api/books/42"], ["/api/loans"]].map(
          (key) => queryClient.getQueryState(key)?.isInvalidated,
        ),
      ).toEqual([true, true]);
    });
  });

  it("sends no delete when the confirmation is declined", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    vi.spyOn(window, "confirm").mockReturnValue(false);
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();
    searchFor("ada");

    await user.click(await screen.findByRole("button", { name: "Delete" }));

    expect(api.lastCall("/api/patrons/7", "DELETE")).toBeUndefined();
  });

  it("opens a patron's staff record from the row, with the admin's export", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    api.on("/api/patron-records/7", {
      body: {
        id: 7,
        surname: "Lovelace",
        given_names: "Ada",
        card_last_four: "1001",
        has_account: false,
        open_loans: [],
        history: [],
        history_more: false,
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
      },
    });
    renderWithProviders(<PatronsPage isAdmin />);
    searchFor("ada");

    fireEvent.click(
      await screen.findByRole("button", { name: "Staff record" }),
    );

    expect(
      await screen.findByRole("button", {
        name: "Export for an access request",
      }),
    ).toBeInTheDocument();
  });

  it("speaks of a Benutzer:in and a Neuanmeldung in German", () => {
    renderWithProviders(<PatronsPage isAdmin />, { locale: Locale.de });

    expect(
      screen.getByRole("heading", { name: "Benutzer:innen" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Neuanmeldung" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("searchbox", { name: "Benutzerkonto suchen" }),
    ).toBeInTheDocument();
  });
});

/** The features answer, with patron accounts on or off as given. */
function accountsOffered(offered: boolean) {
  api.on("/api/settings/features", {
    body: {
      google_books_ready: false,
      goodreads_lookup_enabled: false,
      default_locale: "en",
      library_mode: true,
      public_catalogue_published: false,
      patron_accounts_offered: offered,
    },
  });
}

describe("PatronsPage, a patron's own account", () => {
  const INVITE = "/api/patrons/7/invite";

  beforeEach(() => {
    accountsOffered(true);
  });

  it("draws no Account box and offers no invite where patron accounts are off", async () => {
    accountsOffered(false);
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    renderWithProviders(<PatronsPage isAdmin />);
    searchFor("ada");

    expect(await screen.findByText("Lovelace, Ada")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Account" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Print an invite slip" }),
    ).not.toBeInTheDocument();
  });

  it("draws the Account box where patron accounts are on", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    renderWithProviders(<PatronsPage isAdmin />);
    searchFor("ada");

    expect(
      await screen.findByRole("heading", { name: "Account" }),
    ).toBeInTheDocument();
  });

  it("prints a slip from the invite's own response, and loses the code once it is closed", async () => {
    const user = userEvent.setup();
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    api.on(
      INVITE,
      {
        status: 201,
        body: {
          delivery: "slip",
          expires_at: "2026-12-04T10:00:00Z",
          purpose: "invite",
          invite_code: "ABCD-EFGH-JKMN",
          join_link: null,
        },
      },
      "POST",
    );
    renderWithProviders(<PatronsPage isAdmin />);
    searchFor("ada");

    await user.click(
      await screen.findByRole("button", { name: "Print an invite slip" }),
    );

    expect(await screen.findByText("ABCD-EFGH-JKMN")).toBeInTheDocument();
    expect(expectRequest(api, INVITE, "POST").body).toEqual({
      delivery: "slip",
    });

    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByText("ABCD-EFGH-JKMN")).not.toBeInTheDocument();
  });

  it("says a mailed invite is on its way and shows no code", async () => {
    const user = userEvent.setup();
    api.on(SEARCH, { body: [makePatron({ invite_by_mail: true })] }, "POST");
    api.on(
      INVITE,
      {
        status: 201,
        body: { delivery: "mail", expires_at: "2026-12-04T10:00:00Z" },
      },
      "POST",
    );
    renderWithProviders(<PatronsPage isAdmin />);
    searchFor("ada");

    await user.click(
      await screen.findByRole("button", { name: "Invite by mail" }),
    );

    expect(
      await screen.findByText(
        "The invite is on its way. The code is in the patron's mailbox alone.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
  it("prints a reset slip from the reset's own response for a patron holding an account", async () => {
    const user = userEvent.setup();
    const RESET = "/api/patrons/7/reset";
    api.on(
      SEARCH,
      {
        body: [
          makePatron({
            account: {
              username: "ada.l",
              created_at: "2026-11-01T10:00:00Z",
              last_sign_in_at: null,
              password_set_at: "2026-11-01T10:00:00Z",
              password_set_via: "invite",
            },
          }),
        ],
      },
      "POST",
    );
    api.on(
      RESET,
      {
        status: 201,
        body: {
          delivery: "slip",
          expires_at: "2026-12-04T10:00:00Z",
          purpose: "reset",
          invite_code: "WXYZ-EFGH-JKMN",
          join_link: null,
        },
      },
      "POST",
    );
    renderWithProviders(<PatronsPage isAdmin />);
    searchFor("ada");

    await user.click(
      await screen.findByRole("button", { name: "Print a reset slip" }),
    );

    expect(
      await screen.findByRole("heading", { name: "Reset slip" }),
    ).toBeInTheDocument();
    expect(screen.getByText("WXYZ-EFGH-JKMN")).toBeInTheDocument();
    expect(expectRequest(api, RESET, "POST").body).toEqual({
      delivery: "slip",
    });
    expect(api.lastCall(INVITE)).toBeUndefined();
  });
});

describe("PatronsPage, for a member", () => {
  it("offers the desk search and never the admin's", async () => {
    api.on(
      "/api/patron-search",
      {
        body: {
          patrons: [
            {
              id: 7,
              surname: "Lovelace",
              given_names: "Ada",
              card_last_four: "1001",
              expires_on: null,
            },
          ],
          more: false,
        },
      },
      "POST",
    );
    renderWithProviders(<PatronsPage isAdmin={false} />);

    searchFor("ada");

    expect(await screen.findByText("Card ending 1001")).toBeInTheDocument();
    expect(patronRequests()).toEqual([]);
  });

  it("registers a patron at the desk's door and says the new card's number", async () => {
    api.on(
      "/api/patron-registrations",
      {
        status: 201,
        body: {
          id: 8,
          surname: "Lee",
          given_names: "Pat",
          card_number: "40000000017",
          expires_on: null,
        },
      },
      "POST",
    );
    renderWithProviders(<PatronsPage isAdmin={false} />);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "New patron" }));
    await user.type(screen.getByLabelText("Surname"), "Lee");
    await user.click(screen.getByRole("button", { name: "Register" }));

    expect(await screen.findByRole("status")).toHaveTextContent("40000000017");
    expect(patronRequests()).toEqual([]);
    expect(screen.queryByRole("button", { name: "Print the card" })).toBeNull();
  });
});

/** The features answer in library mode or out of it, patron accounts off. */
function libraryMode(on: boolean) {
  api.on("/api/settings/features", {
    body: {
      google_books_ready: false,
      goodreads_lookup_enabled: false,
      default_locale: "en",
      library_mode: on,
      public_catalogue_published: false,
      patron_accounts_offered: false,
    },
  });
}

/** A sheet of cards to cut, enough for the dialog to ask a plan. */
const CARD_STOCK: LabelStockOut = {
  name: "Cards to cut, A4",
  per_sheet: 10,
  label_width_mm: 85.6,
  label_height_mm: 53.98,
  built_in: true,
  columns: 2,
  rows: 5,
  page_width_mm: 210,
  page_height_mm: 297,
  left_mm: 19.4,
  top_mm: 13.55,
  pitch_across_mm: 85.6,
  pitch_down_mm: 53.98,
  corner_radius_mm: 3.18,
  symbology: "code128",
};

describe("PatronsPage, library cards", () => {
  const CARD_PLAN = "/api/patrons/cards/plan";
  const REPLACE = "/api/patrons/7/card";
  const ISSUED = "20000034";

  beforeEach(() => {
    libraryMode(true);
    api
      .on("/api/labels/stocks", { body: [] })
      .on("/api/labels/profiles", { body: [] })
      .on(
        CARD_PLAN,
        {
          body: { cards: [], pages: 0, printable: 0, skipped: 0, refused: [] },
        },
        "POST",
      );
  });

  it("asks before replacing a card, and replaces nothing when declined", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();
    searchFor("ada");

    await user.click(
      await screen.findByRole("button", { name: "Replace lost card" }),
    );

    const asked = String(confirm.mock.calls[0]?.[0]);
    expect(asked).toContain("Ada Lovelace");
    expect(asked).toContain("Card A-1001 stops lending at once and for good");
    expect(api.lastCall(REPLACE, "POST")).toBeUndefined();
  });

  it("offers to print the new card once one is issued for a lost one", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    api.on(REPLACE, { body: makePatron({ card_number: ISSUED }) }, "POST");
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();
    searchFor("ada");

    await user.click(
      await screen.findByRole("button", { name: "Replace lost card" }),
    );
    expect(await screen.findByRole("status")).toHaveTextContent(
      `Ada Lovelace has a new card, ${ISSUED}. The old card no longer lends`,
    );
    await user.click(screen.getByRole("button", { name: "Print the card" }));

    expect(
      screen.getByRole("heading", { name: "Print library cards" }),
    ).toBeInTheDocument();
  });

  it("registers with no card number typed, asking for one, and offers to print it", async () => {
    api.on(
      "/api/patrons",
      { body: makePatron({ card_number: ISSUED }) },
      "POST",
    );
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "New patron" }));
    expect(
      screen.getByText(/^Leave it empty and a number is issued/),
    ).toBeInTheDocument();
    await user.type(screen.getByLabelText("Surname"), "Lovelace");
    await user.type(screen.getByLabelText("Given names"), "Ada");
    await user.click(screen.getByRole("button", { name: "Register" }));

    expect(expectRequest(api, "/api/patrons", "POST").body).toMatchObject({
      surname: "Lovelace",
      given_names: "Ada",
      card_number: null,
    });
    expect(await screen.findByRole("status")).toHaveTextContent(
      `Ada Lovelace is registered, with card ${ISSUED}.`,
    );
    expect(
      screen.getByRole("button", { name: "Print the card" }),
    ).toBeInTheDocument();
  });

  it("prints one sheet for every patron ticked", async () => {
    api.on("/api/labels/stocks", { body: [CARD_STOCK] });
    api.on(
      SEARCH,
      {
        body: [
          makePatron(),
          makePatron({
            id: 9,
            surname: "Hopper",
            given_names: "Grace",
            card_number: "B-2",
          }),
        ],
      },
      "POST",
    );
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();
    searchFor("ace");

    await user.click(
      await screen.findByRole("checkbox", {
        name: "Select Ada Lovelace",
      }),
    );
    await user.click(
      screen.getByRole("checkbox", {
        name: "Select Grace Hopper",
      }),
    );
    expect(screen.getByText("Selected: 2")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Print their cards" }));

    expect(
      screen.getByRole("heading", { name: "Print library cards" }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(api.lastCall(CARD_PLAN, "POST")?.body).toMatchObject({
        patron_ids: [7, 9],
      }),
    );
  });

  it("keeps a patron ticked under one search while another is ticked under the next", async () => {
    api.on("/api/labels/stocks", { body: [CARD_STOCK] });
    api.on(
      SEARCH,
      (_url, init) => {
        const { q } = JSON.parse(String(init.body)) as { q: string };
        return {
          body:
            q === "ada"
              ? [makePatron()]
              : [
                  makePatron({
                    id: 9,
                    surname: "Hopper",
                    given_names: "Grace",
                    card_number: "B-2",
                  }),
                ],
        };
      },
      "POST",
    );
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();

    searchFor("ada");
    await user.click(
      await screen.findByRole("checkbox", {
        name: "Select Ada Lovelace",
      }),
    );
    searchFor("grace");
    await user.click(
      await screen.findByRole("checkbox", {
        name: "Select Grace Hopper",
      }),
    );
    await user.click(screen.getByRole("button", { name: "Print their cards" }));

    await waitFor(() =>
      expect(api.lastCall(CARD_PLAN, "POST")?.body).toMatchObject({
        patron_ids: [7, 9],
      }),
    );
  });

  it("keeps the patron's name heading outside the tick box's label", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    renderWithProviders(<PatronsPage isAdmin />);
    searchFor("ada");

    const heading = await screen.findByRole("heading", {
      name: "Lovelace, Ada",
    });
    expect(heading.closest("label")).toBeNull();
  });

  it("changes the expiry of every patron ticked and says what it did", async () => {
    api
      .on("/api/fees/categories", { body: [] })
      .on(SEARCH, { body: [makePatron()] }, "POST")
      .on(
        "/api/patrons/batch",
        { body: { updated: 1, unchanged: 0, skipped: 0 } },
        "POST",
      );
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();
    searchFor("ada");

    await user.click(
      await screen.findByRole("checkbox", { name: "Select Ada Lovelace" }),
    );
    await user.click(
      screen.getByRole("button", { name: "Change category or expiry" }),
    );
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Registered until" }),
      "clear",
    );
    await user.click(screen.getByRole("button", { name: "Apply" }));

    expect(
      await screen.findByText(
        "Changed: 1. Already so: 0. No longer registered: 0.",
      ),
    ).toBeInTheDocument();
    expect(api.lastCall("/api/patrons/batch", "POST")?.body).toEqual({
      patron_ids: [7],
      expires_on: null,
    });
  });

  it("asks for the search again once a batch edit lands", async () => {
    api
      .on("/api/fees/categories", { body: [] })
      .on(SEARCH, { body: [makePatron()] }, "POST")
      .on(
        "/api/patrons/batch",
        { body: { updated: 1, unchanged: 0, skipped: 0 } },
        "POST",
      );
    const searches = () =>
      api.calls.filter((call) => call.url.includes(SEARCH)).length;
    renderWithProviders(<PatronsPage isAdmin />);
    const user = userEvent.setup();
    searchFor("ada");
    await user.click(
      await screen.findByRole("checkbox", { name: "Select Ada Lovelace" }),
    );
    const before = searches();
    await user.click(
      screen.getByRole("button", { name: "Change category or expiry" }),
    );
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Registered until" }),
      "clear",
    );
    await user.click(screen.getByRole("button", { name: "Apply" }));

    await waitFor(() => expect(searches()).toBeGreaterThan(before));
  });

  it("offers no card to print outside library mode", async () => {
    libraryMode(false);
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    renderWithProviders(<PatronsPage isAdmin />);
    searchFor("ada");

    await waitFor(() =>
      expect(
        api.calls.some((call) => call.url.includes("/api/settings/features")),
      ).toBe(true),
    );

    expect(
      await screen.findByRole("button", { name: "Replace lost card" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Print card" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("names the card actions in German", async () => {
    api.on(SEARCH, { body: [makePatron()] }, "POST");
    renderWithProviders(<PatronsPage isAdmin />, { locale: Locale.de });
    searchFor("ada", "Benutzerkonto suchen");

    expect(
      await screen.findByRole("button", {
        name: "Verlorenen Ausweis ersetzen",
      }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("button", { name: "Ausweis drucken" }),
    ).toBeInTheDocument();
  });
});
