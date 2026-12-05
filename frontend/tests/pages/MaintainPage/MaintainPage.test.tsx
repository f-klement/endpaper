/**
 * The maintenance page: a scan resolves to copies, one opens its record in
 * maintenance, several are a pick, none is said and creates nothing.
 */

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import type { DeskCopyOut } from "../../../src/api/generated/model";
import { mint } from "../../../src/lib/accession";
import MaintainPage from "../../../src/pages/MaintainPage";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";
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
