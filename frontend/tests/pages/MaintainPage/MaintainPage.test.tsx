/**
 * The maintenance page: a scan resolves to copies, one opens its record in
 * maintenance, several are a pick, none is said and creates nothing. Under the
 * scan field, the reports patrons sent about records and the titles they
 * suggest the library buy.
 */

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import { getGetFeatureFlagsQueryKey } from "../../../src/api/generated/endpoints/settings/settings";
import type {
  DeskCopyOut,
  RecordReportOut,
  SuggestionOut,
} from "../../../src/api/generated/model";
import { mint } from "../../../src/lib/accession";
import MaintainPage from "../../../src/pages/MaintainPage";
import {
  heldOpen,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../utils";
import { loadLazyImportsOf } from "../../lazyImports";

let api: MockApi;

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

beforeEach(() => {
  api = mockApi();
});

// The scanner's decoder loads on the first camera press; pay for that load here,
// not inside a test's waitFor (see lazyImports.ts).
beforeAll(() => loadLazyImportsOf("pages/MaintainPage/MaintainPage.tsx"));

describe("MaintainPage", () => {
  it("draws the scanning strip with maintenance as the current mode", () => {
    renderWithProviders(<MaintainPage />, { route: "/maintain" });

    const current = within(
      screen.getByRole("navigation", { name: "What a scan does here" }),
    )
      .getAllByRole("link")
      .filter((link) => link.getAttribute("aria-current") === "page");
    expect(current.map((link) => link.textContent)).toEqual(["Maintain"]);
  });

  it("opens the record of the one copy a scan names, in maintenance", async () => {
    api.on("/api/books/scanned", { body: [copy({ book_id: 7 })] });
    const { path } = renderWithProviders(<MaintainPage />, {
      route: "/maintain",
    });
    await scan("9780306406157");

    await waitFor(() => expect(path()).toBe("/book/7?maintain=1"));
    expect(api.lastCall("/api/books/scanned")?.url).toContain(
      "code=9780306406157",
    );
  });

  it("offers the copies a scan names when it names several", async () => {
    api.on("/api/books/scanned", {
      body: [copy(), copy({ book_id: 2, title: "Jonathan Strange" })],
    });
    const { path } = renderWithProviders(<MaintainPage />, {
      route: "/maintain",
    });
    const user = await scan("9780306406157");
    const picks = await screen.findAllByRole("button", { name: "This one" });
    await user.click(picks[1]!);

    expect(path()).toBe("/book/2?maintain=1");
  });

  it("says a code names nothing here, and offers to look an ISBN up", async () => {
    api.on("/api/books/scanned", { body: [] });
    renderWithProviders(<MaintainPage />, { route: "/maintain" });
    await scan("9780306406157");

    expect(
      await screen.findByText("Not in this catalogue."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Look this ISBN up to add it" }),
    ).toHaveAttribute("href", "/scan?isbn=9780306406157");
  });

  it("refuses an unreadable code without asking the server", async () => {
    renderWithProviders(<MaintainPage />, { route: "/maintain" });
    await scan("not a code");

    expect(screen.getByRole("alert")).toHaveTextContent(
      "That code is no accession number, ISBN or existing number a copy could carry.",
    );
    expect(api.lastCall("/api/books/scanned")).toBeUndefined();
  });

  it("names a library card as one without asking the server", async () => {
    renderWithProviders(<MaintainPage />, { route: "/maintain" });
    await scan("41234567895");

    expect(screen.getByRole("alert")).toHaveTextContent(
      "That is a library card.",
    );
    expect(api.lastCall("/api/books/scanned")).toBeUndefined();
  });

  it("resolves the code a refused label arrived with", async () => {
    api.on("/api/books/scanned", { body: [copy({ book_id: 3 })] });
    const { path } = renderWithProviders(<MaintainPage />, {
      route: `/maintain?code=${mint(4711)}`,
    });

    await waitFor(() => expect(path()).toBe("/book/3?maintain=1"));
  });
});

function features(libraryMode: boolean, suggestionsTaken = false) {
  api.on("/api/settings/features", {
    body: {
      default_locale: "en",
      goodreads_lookup_enabled: false,
      library_mode: libraryMode,
      purchase_suggestions_taken: suggestionsTaken,
    },
  });
}

function report(overrides: Partial<RecordReportOut> = {}): RecordReportOut {
  return {
    id: 1,
    book_id: 4,
    title: "Piranesi",
    author: "Susanna Clarke",
    body: "The year is wrong.",
    surname: "Lovelace",
    given_names: "Ada",
    card_last_four: "7895",
    card_number: null,
    reported_at: "2026-12-01T09:00:00Z",
    ...overrides,
  };
}

const REPORTS = "/api/record-reports";

describe("MaintainPage, the reports patrons sent", () => {
  it("lists each report in the server's order, naming the patron, opening its copy in maintenance", async () => {
    features(true);
    api.on(REPORTS, {
      body: [
        report(),
        report({
          id: 2,
          book_id: 9,
          title: "Dune",
          body: "Wrong cover",
          card_number: "41234567895",
        }),
      ],
    });
    renderWithProviders(<MaintainPage />, { route: "/maintain" });

    const rows = await screen.findAllByRole("listitem");
    expect(
      rows.map((row) => within(row).getByRole("link").textContent),
    ).toEqual(["Piranesi", "Dune"]);
    expect(within(rows[0]!).getByRole("link")).toHaveAttribute(
      "href",
      "/book/4?maintain=1",
    );
    expect(rows[0]).toHaveTextContent("The year is wrong.");
    expect(rows[0]).toHaveTextContent("Lovelace, Ada · Card ending 7895");
    expect(rows[1]).toHaveTextContent("Card 41234567895");
  });

  it("deletes a report on Done and asks for the list again", async () => {
    features(true);
    const done = () => api.lastCall(`${REPORTS}/5`, "DELETE") !== undefined;
    api.on(REPORTS, async () => ({ body: done() ? [] : [report({ id: 5 })] }));
    api.on(`${REPORTS}/5`, { status: 204 }, "DELETE");
    renderWithProviders(<MaintainPage />, { route: "/maintain" });
    await userEvent.click(await screen.findByRole("button", { name: "Done" }));

    expect(done()).toBe(true);
    await waitFor(() =>
      expect(screen.queryByRole("listitem")).not.toBeInTheDocument(),
    );
  });

  it("holds Done on the report in flight and on no other", async () => {
    features(true);
    const deleting = heldOpen();
    api.on(REPORTS, {
      body: [report({ id: 5 }), report({ id: 6, title: "Dune" })],
    });
    api.on(`${REPORTS}/5`, deleting.respond, "DELETE");
    renderWithProviders(<MaintainPage />, { route: "/maintain" });
    const [first] = await screen.findAllByRole("button", { name: "Done" });
    await userEvent.click(first!);

    await waitFor(() => expect(first).toBeDisabled());
    const [, second] = screen.getAllByRole("button", { name: "Done" });
    expect(second).toBeEnabled();
    deleting.release({ status: 204 });
    await waitFor(() => expect(first).toBeEnabled());
  });

  it("drops a report another member cleared first when its Done is refused", async () => {
    features(true);
    const tried = () => api.lastCall(`${REPORTS}/5`, "DELETE") !== undefined;
    api.on(REPORTS, async () => ({ body: tried() ? [] : [report({ id: 5 })] }));
    api.on(
      `${REPORTS}/5`,
      { status: 404, body: { detail: "Report not found" } },
      "DELETE",
    );
    renderWithProviders(<MaintainPage />, { route: "/maintain" });
    await userEvent.click(await screen.findByRole("button", { name: "Done" }));

    await waitFor(() =>
      expect(screen.queryByRole("listitem")).not.toBeInTheDocument(),
    );
  });

  it("says no try again for a refused report the reread dropped while others stay", async () => {
    features(true);
    const tried = () => api.lastCall(`${REPORTS}/5`, "DELETE") !== undefined;
    const other = report({ id: 6, title: "Dune" });
    api.on(REPORTS, async () => ({
      body: tried() ? [other] : [report({ id: 5 }), other],
    }));
    api.on(
      `${REPORTS}/5`,
      { status: 404, body: { detail: "Report not found" } },
      "DELETE",
    );
    renderWithProviders(<MaintainPage />, { route: "/maintain" });
    const [first] = await screen.findAllByRole("button", { name: "Done" });
    await userEvent.click(first!);

    await waitFor(() =>
      expect(screen.getAllByRole("listitem")).toHaveLength(1),
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("says try again for a refused report that is still listed", async () => {
    features(true);
    api.on(REPORTS, { body: [report({ id: 5 })] });
    api.on(`${REPORTS}/5`, { status: 500, body: { detail: "Boom" } }, "DELETE");
    renderWithProviders(<MaintainPage />, { route: "/maintain" });
    await userEvent.click(await screen.findByRole("button", { name: "Done" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The report could not be marked done. Try again.",
    );
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
  });

  it("asks for no reports in a household", async () => {
    features(false);
    const { queryClient } = renderWithProviders(<MaintainPage />, {
      route: "/maintain",
    });
    await waitFor(() =>
      expect(
        queryClient.getQueryData<{ library_mode: boolean }>(
          getGetFeatureFlagsQueryKey(),
        )?.library_mode,
      ).toBe(false),
    );

    expect(api.lastCall(REPORTS)).toBeUndefined();
    expect(
      screen.queryByRole("heading", { name: "Reported by patrons" }),
    ).not.toBeInTheDocument();
  });
});

function suggestion(overrides: Partial<SuggestionOut> = {}): SuggestionOut {
  return {
    id: 1,
    title: "The Dispossessed",
    author: "Ursula K. Le Guin",
    note: "For the reading group.",
    state: "suggested",
    surname: "Lovelace",
    given_names: "Ada",
    card_last_four: "7895",
    card_number: null,
    suggested_at: "2026-12-01T09:00:00Z",
    decided_at: null,
    ...overrides,
  };
}

const SUGGESTIONS = "/api/purchase-suggestions";

/** The labels of the buttons a row offers, in order. */
function buttonsOf(row: HTMLElement | undefined): (string | null)[] {
  const buttons = within(row!).getAllByRole("button");
  return buttons.map((button) => button.textContent);
}

describe("MaintainPage, the titles patrons suggest buying", () => {
  it("lists each suggestion with its note and patron, an accepted one offering only order and decline", async () => {
    features(true, true);
    api.on(REPORTS, { body: [] });
    api.on(SUGGESTIONS, {
      body: [
        suggestion(),
        suggestion({ id: 2, title: "Dune", author: null, state: "accepted" }),
      ],
    });
    renderWithProviders(<MaintainPage />, { route: "/maintain" });

    const rows = await screen.findAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("The Dispossessed · Ursula K. Le Guin");
    expect(rows[0]).toHaveTextContent("For the reading group.");
    expect(rows[0]).toHaveTextContent("Lovelace, Ada · Card ending 7895");
    expect(buttonsOf(rows[0])).toEqual(["Accept", "Ordered", "Decline"]);
    expect(buttonsOf(rows[1])).toEqual(["Ordered", "Decline"]);
    expect(rows[1]).toHaveTextContent("Accepted");
  });

  it("sends the decision and asks for the list again, which drops a declined one", async () => {
    features(true, true);
    api.on(REPORTS, { body: [] });
    const decided = () => api.lastCall(`${SUGGESTIONS}/4`, "PUT");
    api.on(SUGGESTIONS, async () => ({
      body: decided() ? [] : [suggestion({ id: 4 })],
    }));
    api.on(
      `${SUGGESTIONS}/4`,
      { body: suggestion({ id: 4, state: "declined" }) },
      "PUT",
    );
    renderWithProviders(<MaintainPage />, { route: "/maintain" });
    await userEvent.click(
      await screen.findByRole("button", { name: "Decline" }),
    );

    expect(decided()?.body).toEqual({ state: "declined" });
    await waitFor(() =>
      expect(screen.queryByRole("listitem")).not.toBeInTheDocument(),
    );
  });

  it("says try again when a decision is refused", async () => {
    features(true, true);
    api.on(REPORTS, { body: [] });
    api.on(SUGGESTIONS, { body: [suggestion({ id: 4 })] });
    api.on(
      `${SUGGESTIONS}/4`,
      { status: 500, body: { detail: "Boom" } },
      "PUT",
    );
    renderWithProviders(<MaintainPage />, { route: "/maintain" });
    await userEvent.click(
      await screen.findByRole("button", { name: "Accept" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The suggestion could not be decided. Try again.",
    );
  });

  it("asks for no suggestions while the library takes none", async () => {
    features(true, false);
    api.on(REPORTS, { body: [] });
    const { queryClient } = renderWithProviders(<MaintainPage />, {
      route: "/maintain",
    });
    await waitFor(() =>
      expect(
        queryClient.getQueryData<{ library_mode: boolean }>(
          getGetFeatureFlagsQueryKey(),
        )?.library_mode,
      ).toBe(true),
    );

    expect(api.lastCall(SUGGESTIONS)).toBeUndefined();
    expect(
      screen.queryByRole("heading", { name: "Suggested for purchase" }),
    ).not.toBeInTheDocument();
  });
});
