/** Tests for src/app/routes.tsx: the signed-in route table. */

import { act, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import {
  AuthMode,
  CollectionAccess,
  type FeatureFlagsOut,
} from "../../src/api/generated/model";
import AppRoutes from "../../src/app/routes";
import { rememberCarried } from "../../src/lib/carryOver";
import { makeUser, resetIds } from "../factories";
import { loadLazyImportsOf, unloadable, WARMING } from "../lazyImports";
import { heldOpen, mockApi, renderWithProviders, type MockApi } from "../utils";

let api: MockApi;

/** The backend's reports module, read as text for the path its yearly mail links to. */
const REPORTS = import.meta.glob("../../../backend/reports.py", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

/** No sign-in happens here. */
const noop = () => {};

/** The feature flags of a household, or of a library when `libraryMode`. */
function features(libraryMode: boolean): FeatureFlagsOut {
  return {
    google_books_ready: false,
    goodreads_lookup_enabled: false,
    default_locale: "en",
    library_mode: libraryMode,
  };
}

// Every page here but Home loads on demand, so each is loaded before the first
// test rather than inside its `findBy` budget: see `tests/lazyImports.ts`. The
// budget is `WARMING`, for the reason given there.
beforeAll(() => loadLazyImportsOf("app/routes.tsx"), WARMING);

describe("the pages the route table loads lazily", () => {
  it("each have a loader, so none is first loaded inside a test", () => {
    expect(unloadable("app/routes.tsx")).toEqual([]);
  });
});

beforeEach(() => {
  resetIds();
  api = mockApi();
  api.on("/api/books/tags", { body: [] });
  api.on("/api/collections", { body: [] });
});

describe("AppRoutes", () => {
  it("starts the scan form from the new member's carry when the account changes on the page", async () => {
    // Under proxy, returning to one's own account refetches who is signed in
    // without passing through signed out, so the page stays mounted unless
    // the route remounts it.
    const before = makeUser();
    const after = makeUser();
    rememberCarried(before.id, { isPrivate: true });
    api.on("/api/books/lookup", {
      body: {
        isbn: "9780441013593",
        title: "Dune",
        subtitle: null,
        author: "Frank Herbert",
        publisher: "Chilton",
        year: 1965,
        description: null,
        cover_url: null,
        classifications: [],
        suggested_tag_ids: [],
      },
    });
    const { rerender } = renderWithProviders(
      <AppRoutes user={before} mode={AuthMode.proxy} onSignIn={noop} />,
      { route: "/scan" },
    );
    // Mounted for the first account before the switch, which is the case:
    // a switch while the chunk still loads would mount the second alone.
    await screen.findByRole("textbox", { name: "ISBN" });
    rerender(<AppRoutes user={after} mode={AuthMode.proxy} onSignIn={noop} />);

    const user = userEvent.setup();
    await user.type(
      screen.getByRole("textbox", { name: "ISBN" }),
      "9780441013593",
    );
    await user.click(screen.getByRole("button", { name: "Look up" }));

    await screen.findByRole("button", { name: "Add to Library" });
    expect(
      screen.queryByText("the last one you added was", { exact: false }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("checkbox")).not.toBeChecked();
  });
});

describe("the patron register's route", () => {
  it("opens the register for an admin", async () => {
    renderWithProviders(
      <AppRoutes
        user={makeUser({ is_admin: true })}
        mode={AuthMode.local}
        onSignIn={noop}
      />,
      { route: "/patrons" },
    );

    expect(
      await screen.findByRole("searchbox", { name: "Search patrons" }),
    ).toBeInTheDocument();
  });

  it("is not there for a household member, who meets the 404 page", async () => {
    api.on("/api/settings/features", { body: features(false) });
    renderWithProviders(
      <AppRoutes user={makeUser()} mode={AuthMode.local} onSignIn={noop} />,
      { route: "/patrons" },
    );

    expect(await screen.findByText("Error 404")).toBeInTheDocument();
    expect(
      screen.queryByRole("searchbox", { name: "Search patrons" }),
    ).toBeNull();
  });

  it("shows a library mode member's deep link no 404 page while the flags are still out", async () => {
    const flags = heldOpen();
    api.on("/api/settings/features", flags.respond);
    renderWithProviders(
      <AppRoutes user={makeUser()} mode={AuthMode.local} onSignIn={noop} />,
      { route: "/patrons" },
    );

    expect(
      screen.getByRole("status", { name: "Loading..." }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Error 404")).toBeNull();

    await act(async () => flags.release({ body: features(true) }));

    expect(
      await screen.findByPlaceholderText("Name or card number"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Error 404")).toBeNull();
  });

  it("opens the desk search, not the register, for a member in library mode", async () => {
    api.on("/api/settings/features", { body: features(true) });
    renderWithProviders(
      <AppRoutes user={makeUser()} mode={AuthMode.local} onSignIn={noop} />,
      { route: "/patrons" },
    );

    expect(
      await screen.findByPlaceholderText("Name or card number"),
    ).toBeInTheDocument();
    expect(
      screen.queryByPlaceholderText("Name, email or card number"),
    ).toBeNull();
  });

  it("offers a member in library mode a new patron at the desk", async () => {
    api.on("/api/settings/features", { body: features(true) });
    renderWithProviders(
      <AppRoutes user={makeUser()} mode={AuthMode.local} onSignIn={noop} />,
      { route: "/patrons" },
    );

    expect(
      await screen.findByRole("button", { name: "New patron" }),
    ).toBeInTheDocument();
  });

  it("offers a household member no new patron", async () => {
    api.on("/api/settings/features", { body: features(false) });
    renderWithProviders(
      <AppRoutes user={makeUser()} mode={AuthMode.local} onSignIn={noop} />,
      { route: "/patrons" },
    );

    expect(await screen.findByText("Error 404")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New patron" })).toBeNull();
  });

  it("offers a member no reset to send, since the register is not drawn for one", () => {
    renderWithProviders(
      <AppRoutes user={makeUser()} mode={AuthMode.local} onSignIn={noop} />,
      { route: "/patrons" },
    );

    expect(
      screen.queryByRole("button", { name: "Print a reset slip" }),
    ).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Send a reset by mail" }),
    ).toBeNull();
  });
});

describe("the setup's route", () => {
  it("is not there for a member, who meets the 404 page", () => {
    renderWithProviders(
      <AppRoutes user={makeUser()} mode={AuthMode.local} onSignIn={noop} />,
      { route: "/setup" },
    );

    expect(screen.getByText("Error 404")).toBeInTheDocument();
  });
});

describe("the stocktake's route", () => {
  it("offers a member the way to file the unexpected copies on the checked shelf", async () => {
    api.on(
      "/api/stocktakes/3",
      {
        body: {
          id: 3,
          location: "Hall",
          started_at: "2026-11-27T10:00:00Z",
          closed_at: null,
          report: {
            sightings: 1,
            missing: [],
            on_loan: [],
            seen_while_out: [],
            unexpected: [
              { book_id: 9, title: "Piranesi", matched_by: "label" },
            ],
            unknown: [],
          },
        },
      },
      "GET",
    );
    renderWithProviders(
      <AppRoutes user={makeUser()} mode={AuthMode.local} onSignIn={noop} />,
      { route: "/stocktake?id=3" },
    );

    expect(
      await screen.findByRole("button", { name: "File these here" }),
    ).toBeInTheDocument();
  });
});

/** An open walk of the reserved collection Reference that saw one copy shelved elsewhere. */
function stubReservedWalk() {
  api.on(
    "/api/stocktakes/4",
    {
      body: {
        id: 4,
        location: null,
        collection: {
          id: 6,
          name: "Reference",
          access: CollectionAccess.reserved,
        },
        started_at: "2026-11-27T10:00:00Z",
        closed_at: null,
        report: {
          sightings: 1,
          missing: [],
          on_loan: [],
          seen_while_out: [],
          unexpected: [{ book_id: 9, title: "Piranesi", matched_by: "label" }],
          unknown: [],
        },
      },
    },
    "GET",
  );
}

describe("the stocktake's route on a reserved collection", () => {
  it("offers an admin the way to file the unexpected copies into it", async () => {
    stubReservedWalk();
    renderWithProviders(
      <AppRoutes
        user={makeUser({ is_admin: true })}
        mode={AuthMode.local}
        onSignIn={noop}
      />,
      { route: "/stocktake?id=4" },
    );

    expect(
      await screen.findByRole("button", { name: "File these here" }),
    ).toBeInTheDocument();
  });

  it("offers a member no way to file into it", async () => {
    stubReservedWalk();
    renderWithProviders(
      <AppRoutes user={makeUser()} mode={AuthMode.local} onSignIn={noop} />,
      { route: "/stocktake?id=4" },
    );

    expect(await screen.findByText("Piranesi")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "File these here" }),
    ).not.toBeInTheDocument();
  });
});

describe("the library statistics route", () => {
  it("opens the statistics for a member in library mode", async () => {
    api.on("/api/settings/features", { body: features(true) });
    api.on("/api/statistics/overview", {
      body: {
        period: { start: "2026-11-01", last: "2026-11-30" },
        comparison: null,
        tiles: [],
      },
    });
    renderWithProviders(
      <AppRoutes user={makeUser()} mode={AuthMode.local} onSignIn={noop} />,
      { route: "/statistics" },
    );

    expect(
      await screen.findByRole("heading", { name: "Library Statistics" }),
    ).toBeInTheDocument();
  });

  it("is not there for an admin outside library mode, who meets the 404 page", async () => {
    api.on("/api/settings/features", { body: features(false) });
    renderWithProviders(
      <AppRoutes
        user={makeUser({ is_admin: true })}
        mode={AuthMode.local}
        onSignIn={noop}
      />,
      { route: "/statistics" },
    );

    expect(await screen.findByText("Error 404")).toBeInTheDocument();
    expect(api.lastCall("/api/statistics/overview")).toBeUndefined();
  });

  it("opens the cash up for an admin in library mode", async () => {
    api.on("/api/settings/features", { body: features(true) });
    api.on("/api/statistics/cash-up", {
      body: {
        day: "2026-11-18",
        currency: "EUR",
        currency_exponent: 2,
        taken: [],
        voided: [],
        totals: [],
      },
    });
    renderWithProviders(
      <AppRoutes
        user={makeUser({ is_admin: true })}
        mode={AuthMode.local}
        onSignIn={noop}
      />,
      { route: "/statistics/cash-up" },
    );

    expect(
      await screen.findByRole("heading", { name: "Cash up" }),
    ).toBeInTheDocument();
  });

  it("opens the yearly return for an admin at the path the yearly mail links to", async () => {
    // `RETURN_PATH` in the backend's reports builds the mail's link; a route
    // moved without it would send every admin's link to the 404 page.
    const path = /^RETURN_PATH: Final = "(.+)"$/m.exec(
      Object.values(REPORTS).join(""),
    )?.[1];
    expect(path).toBeDefined();
    api.on("/api/settings/features", { body: features(true) });
    api.on("/api/statistics/return/mappings", {
      body: { collections: [], places: [] },
    });
    api.on("/api/statistics/return/2025", {
      body: {
        year: 2025,
        currency: null,
        ended: true,
        edition: 2025,
        lines: [],
      },
    });
    renderWithProviders(
      <AppRoutes
        user={makeUser({ is_admin: true })}
        mode={AuthMode.local}
        onSignIn={noop}
      />,
      { route: `${path}?year=2025` },
    );

    expect(
      await screen.findByRole("heading", { name: "Yearly return 2025" }),
    ).toBeInTheDocument();
  });

  it("keeps the cash up from a member, who meets the 404 page", async () => {
    api.on("/api/settings/features", { body: features(true) });
    renderWithProviders(
      <AppRoutes user={makeUser()} mode={AuthMode.local} onSignIn={noop} />,
      { route: "/statistics/cash-up" },
    );

    expect(await screen.findByText("Error 404")).toBeInTheDocument();
    expect(api.lastCall("/api/statistics/cash-up")).toBeUndefined();
  });
});

describe("the fetch inbox's route", () => {
  it("opens the inbox for a member in library mode", async () => {
    api.on("/api/settings/features", { body: features(true) });
    api.on(/\/api\/pickups\?/, { body: [] });
    api.on("/api/pickups/counts", {
      body: { to_fetch: 0, on_the_counter: 0, to_put_back: 0, to_fill: 0 },
    });
    renderWithProviders(
      <AppRoutes user={makeUser()} mode={AuthMode.local} onSignIn={noop} />,
      { route: "/desk/pickups" },
    );

    expect(
      await screen.findByRole("heading", { name: "Pickups" }),
    ).toBeInTheDocument();
  });

  it("is not there in a household, which meets the 404 page", async () => {
    api.on("/api/settings/features", { body: features(false) });
    renderWithProviders(
      <AppRoutes
        user={makeUser({ is_admin: true })}
        mode={AuthMode.local}
        onSignIn={noop}
      />,
      { route: "/desk/pickups" },
    );

    expect(await screen.findByText("Error 404")).toBeInTheDocument();
    expect(api.lastCall("/api/pickups")).toBeUndefined();
  });
});
