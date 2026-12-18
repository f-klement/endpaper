/** Tests for src/pages/PatronsPage/components/DeskSearch.tsx: a member's search at the desk. */

import { act, fireEvent, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  Locale,
  type PatronFindOut,
  type PatronFoundOut,
  type PatronRecordOut,
} from "../../../../src/api/generated/model";
import DeskSearch from "../../../../src/pages/PatronsPage/components/DeskSearch";
import { DEBOUNCE_MS } from "../../../../src/pages/components/SearchBar";
import {
  expectRequest,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../../utils";

const FIND = "/api/patron-search";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
});

function found(overrides: Partial<PatronFoundOut> = {}): PatronFoundOut {
  return {
    id: 7,
    surname: "Lovelace",
    given_names: "Ada",
    card_last_four: "1001",
    expires_on: "2099-12-31",
    ...overrides,
  };
}

/** A record with nothing on it, which is all opening one needs. */
const RECORD: PatronRecordOut = {
  id: 7,
  surname: "Lovelace",
  given_names: "Ada",
  card_last_four: "1001",
  renews_free: false,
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
};

function answer(patrons: PatronFoundOut[], more = false): PatronFindOut {
  return { patrons, more };
}

/** Type a term and let the search box's debounce run out on a clock of the step's own. */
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

describe("DeskSearch", () => {
  it("asks for nothing before a term is typed", () => {
    renderWithProviders(<DeskSearch />);

    expect(
      screen.getByText(
        "Search by name, by the whole card number or by its last four characters.",
      ),
    ).toBeInTheDocument();
    expect(api.calls.filter((call) => call.url.includes(FIND))).toEqual([]);
  });

  it("sends the term alone in the body, with no limit and no page", async () => {
    api.on(FIND, { body: answer([found()]) }, "POST");
    renderWithProviders(<DeskSearch />);

    searchFor("ada");

    await screen.findByText("Lovelace, Ada");
    const request = expectRequest(api, FIND, "POST");
    expect(request.body).toEqual({ q: "ada" });
    expect(request.url).not.toContain("ada");
  });

  it("shows a match's name surname first, its card's last four and its registration", async () => {
    api.on(FIND, { body: answer([found()]) }, "POST");
    renderWithProviders(<DeskSearch />);

    searchFor("ada");

    expect(await screen.findByText("Lovelace, Ada")).toBeInTheDocument();
    expect(screen.getByText("Card ending 1001")).toBeInTheDocument();
    expect(screen.getByText(/^Registered until/)).toBeInTheDocument();
  });

  it("opens a match's staff record over the search from its name", async () => {
    api.on(FIND, { body: answer([found()]) }, "POST");
    api.on("/api/patron-records/7", { body: RECORD });
    renderWithProviders(<DeskSearch />);

    searchFor("ada");

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Open the staff record of Lovelace, Ada",
      }),
    );

    expect(
      await screen.findByRole("heading", {
        name: "Staff record: Lovelace, Ada",
      }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Export for an access request" }),
    ).toBeNull();
  });

  it("marks a lapsed registration as expired in words", async () => {
    api.on(
      FIND,
      { body: answer([found({ expires_on: "2001-02-03" })]) },
      "POST",
    );
    renderWithProviders(<DeskSearch />);

    searchFor("ada");

    const row = (await screen.findByText("Lovelace, Ada")).closest("li")!;
    expect(
      within(row).getByText(/^Registration expired on/),
    ).toBeInTheDocument();
  });

  it("says a narrower search is needed when more matched than are shown", async () => {
    api.on(FIND, { body: answer([found()], true) }, "POST");
    renderWithProviders(<DeskSearch />);

    searchFor("le");

    expect(
      await screen.findByText(
        "More patrons match than are shown. A narrower search finds them.",
      ),
    ).toBeInTheDocument();
  });

  it("says nothing of more when every match is shown", async () => {
    api.on(FIND, { body: answer([found()]) }, "POST");
    renderWithProviders(<DeskSearch />);

    searchFor("ada");

    await screen.findByText("Lovelace, Ada");
    expect(screen.queryByText(/narrower search/)).toBeNull();
  });

  it("says when no patron matches", async () => {
    api.on(FIND, { body: answer([]) }, "POST");
    renderWithProviders(<DeskSearch />);

    searchFor("zzz");

    expect(
      await screen.findByText("No patron matches that search."),
    ).toBeInTheDocument();
  });

  it("shows the refusal when the search fails", async () => {
    api.on(FIND, { status: 500, body: { detail: "Broken" } }, "POST");
    renderWithProviders(<DeskSearch />);

    searchFor("ada");

    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("speaks of a card's last digits in German", async () => {
    api.on(FIND, { body: answer([found()]) }, "POST");
    renderWithProviders(<DeskSearch />, { locale: Locale.de });

    searchFor("ada", "Benutzerkonto suchen");

    expect(
      await screen.findByText("Ausweis endet auf 1001"),
    ).toBeInTheDocument();
  });
});
