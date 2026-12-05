/** Tests for src/app/App.tsx: the session gate and route table. */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import {
  afterAll,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import type { QueryClient } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";

import { AuthMode } from "../../src/api/generated/model";
import App from "../../src/app/App";
import { BAR_OFFSET } from "../../src/app/components/NavBar";
import { createTestQueryClient, mockApi, signIn, type MockApi } from "../utils";
import { SETTINGS_ROUTES } from "../../src/pages/SettingsPage/types";
import { makeBookPage, makeStats, makeUser, resetIds } from "../factories";
import { stationPreference } from "../../src/lib/station";
import { lecternPreference } from "../../src/lib/visit";
import { setLecternToken } from "../../src/api/mutator";
import { loadLazyImportsOf } from "../lazyImports";

let api: MockApi;

// The station and every page but Home load on demand: loaded here, before the
// first test, rather than inside a `findBy` budget (`tests/lazyImports.ts`).
// **Its own budget, because it is a cold transform of every page and asserts
// nothing**: on a starved node it ran past the ten second hook default, red
// with no test run. A slow load is no defect this file is here to catch.
const WARMING = 60_000;
beforeAll(() => loadLazyImportsOf("app/App.tsx"), WARMING);

beforeEach(() => {
  resetIds();
  api = mockApi();
  api.on("/auth/config", {
    body: { auth_mode: AuthMode.local, registration_enabled: true },
  });
  api.on("/api/settings/login-image", {
    status: 404,
    body: { detail: "none" },
  });
  api.on("/api/books/tags", { body: [] });
  // The shell asks for it as soon as it knows who is signed in. Stubbed here
  // rather than left unhandled, because an unhandled request in this suite is
  // meant to be a failure and this one would be swallowed by the hook.
  api.on("/api/users/me/appearance", {
    body: { palette: null, mode: null, wallpaper: null },
  });
  api.on(/\/api\/books\?/, { body: makeBookPage([]) });
  api.on("/api/stats", { body: makeStats() });
  // App owns a real BrowserRouter, so the path is jsdom's own and survives
  // between tests. Reset it, or one test's deep link decides the next one.
  window.history.pushState({}, "", "/");
});

/**
 * The App of the current module registry. `renderFreshApp` resets the
 * registry, and an App imported before that would load its lazy pages as
 * second copies, whose `useTranslation` finds no provider from the first.
 */
let CurrentApp = App;

function renderApp() {
  // App owns its own router and providers, so it is rendered directly rather
  // than through renderWithProviders, which would nest a second router.
  return render(<CurrentApp queryClient={createTestQueryClient()} />);
}

describe("App", () => {
  it("shows the login page when signed out", async () => {
    renderApp();
    expect(
      await screen.findByRole("button", { name: "Sign In" }),
    ).toBeInTheDocument();
  });

  it("hides the sidebar when signed out", async () => {
    // No signed in chrome without an account. The published catalogue is the
    // one route that renders signed out, and it draws its own header rather
    // than the NavBar: see the test below.
    renderApp();
    await screen.findByRole("button", { name: "Sign In" });
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("renders the published catalogue without an account", async () => {
    // The one deliberate hole in the session gate, and it publishes nothing on
    // its own: the endpoint behind it answers 404 unless an admin has turned on
    // both library mode and the publish switch.
    api.on(/\/api\/public\/books/, {
      body: { items: [], total: 0, page: 1, page_size: 24 },
    });
    window.history.pushState({}, "", "/catalogue");
    renderApp();

    expect(
      await screen.findByRole("heading", { name: /Catalogue/ }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Sign In" }),
    ).not.toBeInTheDocument();
  });

  it("draws no signed in navigation on the public catalogue", async () => {
    api.on(/\/api\/public\/books/, {
      body: { items: [], total: 0, page: 1, page_size: 24 },
    });
    window.history.pushState({}, "", "/catalogue");
    renderApp();
    await screen.findByRole("heading", { name: /Catalogue/ });

    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("opens the patron join page without an account", async () => {
    // The second hole in the session gate: a patron arrives signed out, and
    // the page signs nobody in.
    window.history.pushState({}, "", "/patron/join");
    renderApp();

    expect(
      await screen.findByRole("heading", { name: "Open your library account" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Sign In" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("opens the reset page without an account", async () => {
    window.history.pushState({}, "", "/patron/reset");
    renderApp();

    expect(
      await screen.findByRole("heading", { name: "Set a new password" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Sign In" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("opens a patron's own page at /patron, with no member login", async () => {
    window.history.pushState({}, "", "/patron");
    renderApp();

    expect(
      await screen.findByRole("heading", { name: "Your library account" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Sign In" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("opens the patron's page at /patron/ too", async () => {
    window.history.pushState({}, "", "/patron/");
    renderApp();

    expect(
      await screen.findByRole("heading", { name: "Your library account" }),
    ).toBeInTheDocument();
  });

  it("still sends every other signed out path to the login page", async () => {
    // The hole is exactly one path. A route table that let `/catalogue` through
    // by prefix would let `/catalogue-of-members` through too.
    window.history.pushState({}, "", "/stats");
    renderApp();

    expect(
      await screen.findByRole("button", { name: "Sign In" }),
    ).toBeInTheDocument();
  });

  it("shows the library and the top bar when signed in", async () => {
    signIn(makeUser({ username: "kim" }));
    renderApp();

    expect(
      await screen.findByRole("heading", { name: /Library/ }),
    ).toBeInTheDocument();
    // Scoped to the bar: Home renders its own "+ Scan" link too.
    const bar = within(screen.getByRole("navigation"));
    expect(bar.getByRole("link", { name: "Scan" })).toHaveAttribute(
      "href",
      "/scan",
    );
  });

  it("leaves room for the fixed bar rather than under it", async () => {
    // The bar is fixed, so the content needs padding of its own or the first
    // thing on every page sits behind it. Asserted against the exported
    // offset rather than a literal, so the two cannot drift apart here.
    signIn(makeUser({ username: "kim" }));
    const { container } = renderApp();
    await screen.findByRole("heading", { name: /Library/ });

    expect(container.querySelector(`.${BAR_OFFSET}`)).toBeInTheDocument();
  });

  it("puts no appearance picker in front of the login screen", async () => {
    // `ThemeProvider` sits above the session gate and does not unmount on sign
    // out, so a picker reachable from here would write a choice into the cache
    // of the member who left and move `last` to them. That is the failure
    // `ThemeProvider.release` exists to prevent, and the route table is what
    // keeps it out of reach: every path renders the login page signed out.
    window.history.pushState({}, "", "/settings/appearance/theme");
    renderApp();
    await screen.findByRole("button", { name: "Sign In" });

    expect(
      screen.queryByRole("group", { name: "Palette" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("group", { name: "Wallpaper" }),
    ).not.toBeInTheDocument();
  });

  it("reaches the appearance picker once there is a session", async () => {
    signIn(makeUser({ username: "kim" }));
    window.history.pushState({}, "", "/settings/appearance/theme");
    renderApp();

    expect(
      await screen.findByRole("group", { name: "Palette" }),
    ).toBeInTheDocument();
  });

  it("survives a corrupt cached account", async () => {
    localStorage.setItem("token", "t");
    localStorage.setItem("user", "{not json");
    renderApp();

    // Falls back to signed-out rather than white-screening.
    expect(
      await screen.findByRole("button", { name: "Sign In" }),
    ).toBeInTheDocument();
  });
});

describe("the first run gate", () => {
  it("draws the first run for an admin while nobody has chosen", async () => {
    api.on(/\/api\/settings$/, { body: { setup_pending: true } });
    signIn(makeUser({ username: "kim", is_admin: true }));
    renderApp();

    expect(
      await screen.findByRole("heading", { name: "Set up this installation" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: /Library/ }),
    ).not.toBeInTheDocument();
  });

  it("draws the app for an admin once a choice is stored", async () => {
    api.on(/\/api\/settings$/, { body: { setup_pending: false } });
    signIn(makeUser({ username: "kim", is_admin: true }));
    renderApp();

    expect(
      await screen.findByRole("heading", { name: /Library/ }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Set up this installation" }),
    ).not.toBeInTheDocument();
  });

  it("never draws it for a member, and asks nothing to decide", async () => {
    api.on(/\/api\/settings$/, { body: { setup_pending: true } });
    signIn(makeUser({ username: "kim" }));
    renderApp();

    await screen.findByRole("heading", { name: /Library/ });
    expect(
      screen.queryByRole("heading", { name: "Set up this installation" }),
    ).not.toBeInTheDocument();
    expect(
      api.calls.filter((call) => call.url.endsWith("/api/settings")),
    ).toEqual([]);
  });

  it("asks nothing on a Lectern, which reads the catalogue signed out", async () => {
    api.on(/\/api\/settings$/, { status: 401, body: { detail: "no" } });
    api.on(/\/api\/public\/books/, {
      body: { items: [], total: 0, page: 1, page_size: 24 },
    });
    window.history.pushState({}, "", "/catalogue");
    renderApp();

    await screen.findByRole("heading", { name: /Catalogue/ });
    expect(
      api.calls.filter((call) => call.url.endsWith("/api/settings")),
    ).toEqual([]);
  });
});

describe("App under proxy auth", () => {
  beforeEach(() => {
    api.on("/auth/config", {
      body: { auth_mode: AuthMode.proxy, registration_enabled: false },
    });
  });

  it("shows no auth screen at all", async () => {
    // The upstream authenticated the request and named the member in a
    // header. There is no password here to ask for.
    api.on("/auth/me", { body: makeUser({ username: "kim" }) });
    renderApp();

    expect(
      await screen.findByRole("heading", { name: /Library/ }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Sign In" }),
    ).not.toBeInTheDocument();
  });

  it("ignores a stale account in localStorage", async () => {
    signIn(makeUser({ username: "stale" }));
    api.on("/auth/me", { body: makeUser({ username: "kim" }) });
    renderApp();

    expect(
      await screen.findByRole("button", { name: /kim/ }),
    ).toBeInTheDocument();
  });

  it("offers a proxy admin every settings screen", async () => {
    // The regression this exists for: the settings index took `is_admin` from
    // `localStorage["user"]` for one round. Under proxy that key is written
    // only by `signIn`, which fires only on a switch into a test account, and
    // a test account is never an admin, so it is null for a proxy admin
    // always. They were offered the four non admin entries, the rest reachable
    // only by typing the URL.
    //
    // It has to be asserted here rather than in `SettingsPage.test.tsx`,
    // because the account is a prop now and a unit test can only assert what
    // it passed in. What was wrong was where `AppRoutes` reads the identity,
    // and under proxy that is `me.data`.
    api.on("/auth/me", { body: makeUser({ username: "kim", is_admin: true }) });
    // In library mode, since one screen is listed only there: "every settings
    // screen" is the whole table only where every entry can be offered.
    api.on("/api/settings/features", {
      body: {
        default_locale: "en",
        goodreads_lookup_enabled: false,
        library_mode: true,
      },
    });
    window.history.pushState({}, "", "/settings");
    renderApp();

    await screen.findByRole("heading", { name: "Settings" });
    // Scoped to the index's own nav: the whole app is rendered here, so the
    // bar's links are on the page too.
    const index = screen.getByRole("navigation", { name: "Settings" });
    // The library only entry waits on the flags, which arrive after the
    // heading.
    await within(index).findByRole("link", { name: /Welcome screen/ });
    expect(
      within(index)
        .getAllByRole("link")
        .map((link) => link.getAttribute("href")),
      // Derived from the table rather than restated. This list was written out
      // and went stale twice on the night two changes each added a route: what
      // is under test here is that a **proxy** admin is recognised as one, not
      // which routes exist, and `SettingsPage/types.test.ts` is what pins the
      // table itself.
    ).toEqual(SETTINGS_ROUTES.map((route) => route.path));
    expect(localStorage.getItem("user")).toBeNull();
  });

  it("reports an unidentified caller rather than a login form", async () => {
    // Almost always a deployment mistake, and a form nobody can use is worse
    // than saying so: this deployment has no local passwords to offer.
    api.on("/auth/me", { status: 401, body: { detail: "nope" } });
    renderApp();

    expect(
      await screen.findByRole("heading", { name: "Something broke" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Sign In" }),
    ).not.toBeInTheDocument();
  });
});

describe("a session that ended at the reverse proxy", () => {
  // The bug this describes was reported live: a page that reloaded for ever
  // behind a spinner, with two tabs open. Two faults composed to make it, and
  // neither was wrong on its own, which is why a header assertion and a config
  // assertion would both have passed while the app looped. So it is asserted
  // as behaviour: given the answer an expired portal session gives, the app
  // must end up somewhere a person can act on, having reloaded at most once.
  //
  // Fault 1 was the request: with no Accept header the browser sends a
  // wildcard, and Authelia redirects anything that accepts text/html rather
  // than answering 401. Fault 2 was the reload: the service worker precached
  // index.html, so `/` was served from cache and the portal never saw the
  // navigation that would have let it sign the reader back in.

  /** The key `mutator.ts` records its reload under, per tab. */
  const MARKER = "endpaper.edge-reload";

  beforeEach(() => {
    // Replaced wholesale rather than spied on, because a reload in a test
    // environment is not a reload. `search` and `hash` are part of the stub
    // because App owns a real BrowserRouter, which reads all three to build
    // its first entry: without them the initial path is "/undefinedundefined".
    Object.defineProperty(window, "location", {
      configurable: true,
      value: {
        href: "http://localhost/",
        origin: "http://localhost",
        pathname: "/",
        search: "",
        hash: "",
        reload: vi.fn<Location["reload"]>(),
      },
    });
  });

  /**
   * Mount a fresh copy of the app, standing in for a fresh document.
   *
   * `mutator.ts` remembers in module state whether this page load has already
   * asked for a reload, because its lifetime is meant to be the document's. A
   * second test is a second page load, so it needs a second module.
   */
  async function renderFreshApp(queryClient = createTestQueryClient()) {
    vi.resetModules();
    ({ default: CurrentApp } = await import("../../src/app/App"));
    return render(<CurrentApp queryClient={queryClient} />);
  }

  // The registry is left reset, so warm the copies a later test's `CurrentApp`
  // will load, as the file's `beforeAll` warmed the first.
  afterAll(() => loadLazyImportsOf("app/App.tsx"), WARMING);

  /** What an expired portal cookie does to every request, not just the API. */
  function expireEverything() {
    // Under `redirect: "manual"` the 302 arrives as an opaque redirect.
    // Registered last, so it wins over the stubs in the outer beforeEach.
    api.on(/./, { status: 0, type: "opaqueredirect" });
  }

  it("reloads once for the whole batch, and claims nothing yet", async () => {
    // Six requests are in flight on this screen, so an expiry resolves six
    // opaque redirects together. Counting calls rather than page loads made
    // five of them believe they were looping, and put up a screen saying
    // reloading had not helped before the reload had even happened.
    signIn(makeUser({ username: "kim" }));
    expireEverything();

    await renderFreshApp();

    await waitFor(() =>
      expect(window.location.reload).toHaveBeenCalledTimes(1),
    );
    expect(
      screen.queryByRole("heading", { name: "Your session ended" }),
    ).not.toBeInTheDocument();
  });

  it("says so instead of reloading again, once a page load already has", async () => {
    // The marker is what survives a reload, so a marker plus a fresh module is
    // the state a reloaded tab boots into. This is the loop, broken: the
    // reader gets a sentence and a button rather than another reload.
    sessionStorage.setItem(MARKER, String(Date.now() - 1000));
    signIn(makeUser({ username: "kim" }));
    expireEverything();

    await renderFreshApp();

    expect(
      await screen.findByRole("heading", { name: "Your session ended" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Sign in again" }),
    ).toBeInTheDocument();
    expect(window.location.reload).not.toHaveBeenCalled();
  });

  it("does not leave the reader on the spinner", async () => {
    // The reported symptom, and the reason this screen exists at all. The
    // shell was showing "Signing you in" when the requests started being
    // redirected, and nothing ever replaced it.
    sessionStorage.setItem(MARKER, String(Date.now() - 1000));
    signIn(makeUser({ username: "kim" }));
    expireEverything();

    await renderFreshApp();

    await screen.findByRole("heading", { name: "Your session ended" });
    expect(screen.queryByText("Signing you in")).not.toBeInTheDocument();
  });

  it("does not keep the library in memory behind the dead end", async () => {
    // This branch neither reloads nor navigates, so it is the only way a
    // session ends while the document lives on. Without emptying the cache the
    // QueryClient goes on holding every book the reader fetched, behind a
    // screen telling them their session is over.
    sessionStorage.setItem(MARKER, String(Date.now() - 1000));
    signIn(makeUser({ username: "kim" }));
    const client = createTestQueryClient();

    await renderFreshApp(client);
    await screen.findByRole("heading", { name: /Library/ });
    const fetched = () =>
      client
        .getQueryCache()
        .getAll()
        .filter((query) => query.state.data !== undefined);
    // Or the assertion below is true of an empty cache and proves nothing.
    expect(fetched().length).toBeGreaterThan(0);

    expireEverything();
    // Inside act: the refetch is driven from the test rather than from a user
    // event, and its rejection is what flips the shell to the dead end.
    await act(async () => {
      await client.refetchQueries();
    });

    await screen.findByRole("heading", { name: "Your session ended" });
    expect(fetched()).toEqual([]);
  });
});

describe("a scanning station", () => {
  it("whose token stopped working says so rather than offering a login form", async () => {
    stationPreference.write("Shelf");
    renderApp();

    expect(await screen.findByText(/no longer works/)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Sign In" }),
    ).not.toBeInTheDocument();
  });

  it("that is joined draws its own screen, with the catalogue in the building at /catalogue", async () => {
    signIn(makeUser({ username: "kim" }));
    stationPreference.write("Shelf");
    api.on(/\/api\/visit\/books/, {
      body: { items: [], total: 0, page: 1, page_size: 24 },
    });
    window.history.pushState({}, "", "/catalogue");
    renderApp();

    expect(
      await screen.findByText("Scanning station: Shelf"),
    ).toBeInTheDocument();
    expect(
      await screen.findByText("This catalogue has nothing in it yet."),
    ).toBeInTheDocument();
    expect(api.lastCall(/\/api\/public\/books/)).toBeUndefined();
  });

  it("acting for an admin is never asked to set up, and never asks the settings it may not read", async () => {
    // A station token answers 401 off its own routes, and a 401 signs the
    // browser out: asking here would end the station.
    api.on(/\/api\/settings$/, { status: 401, body: { detail: "no" } });
    signIn(makeUser({ username: "kim", is_admin: true }));
    stationPreference.write("Shelf");
    renderApp();

    expect(
      await screen.findByText("Scanning station: Shelf"),
    ).toBeInTheDocument();
    expect(
      api.calls.filter((call) => call.url.endsWith("/api/settings")),
    ).toEqual([]);
  });

  it("spends a code opened on it rather than leaving it in the address", async () => {
    signIn(makeUser({ username: "kim" }));
    stationPreference.write("Shelf");
    api.on(
      "/api/stations/redeem",
      { status: 403, body: { detail: "no" } },
      "POST",
    );
    window.history.pushState({}, "", "/enrol#s3cret");
    renderApp();

    expect(
      await screen.findByText(/This code does not join a station/),
    ).toBeInTheDocument();
    expect(window.location.hash).toBe("");
  });
});

/** The reads a Lectern makes that need no token, so cannot end its pass. */
const PUBLIC_READS = new Set([
  "/api/settings/features",
  "/api/welcome",
  "/api/library/public",
  "/api/library/legal/public",
]);

describe("a Lectern", () => {
  beforeEach(() => {
    lecternPreference.write("Hall");
    setLecternToken("lectern");
    api.on("/api/welcome", { body: { images: [] } });
    api.on("/api/library/public", { body: { name: "Town Library" } });
    api.on("/api/library/legal/public", { body: {} });
  });

  it("whose pass a 401 ended says so and never draws the login form", async () => {
    signIn(makeUser({ username: "kim" }));
    api.on(/\/api\/visit\/books/, { status: 401, body: {} });
    api.on("/api/visit/pass", { status: 401, body: {} });
    window.history.pushState({}, "", "/visit");
    renderApp();

    expect(await screen.findByText(/pass has ended/)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Sign In" }),
    ).not.toBeInTheDocument();
    expect(localStorage.getItem("token")).toBe("test-token");
  });

  it("opened on /login lands on /visit and draws the catalogue from /api/visit and public reads alone", async () => {
    // Any route the token cannot reach answers 401, as the server does, which
    // ends the pass on screen. The public reads are the exceptions.
    api.on(
      /^(?!.*\/api\/(?:visit\/|settings\/features|welcome|library\/public|library\/legal\/public))/,
      {
        status: 401,
        body: {},
      },
    );
    api.on(/\/api\/visit\/books/, {
      body: { items: [], total: 0, page: 1, page_size: 24 },
    });
    api.on("/api/visit/pass", {
      body: { label: "Hall", ends_at: "2027-02-01T00:00:00Z" },
    });
    window.history.pushState({}, "", "/login");
    renderApp();

    expect(
      await screen.findByText("This catalogue has nothing in it yet."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/pass has ended/)).not.toBeInTheDocument();
    const outside = api.calls
      .map((call) => new URL(call.url, "http://x").pathname)
      .filter(
        (path) => !path.startsWith("/api/visit/") && !PUBLIC_READS.has(path),
      );
    expect(outside).toEqual([]);
  });

  it("starts on its welcome screen", async () => {
    api.on(/\/api\/visit\/books/, {
      body: { items: [], total: 0, page: 1, page_size: 24 },
    });
    api.on("/api/visit/pass", {
      body: { label: "Hall", ends_at: "2027-02-01T00:00:00Z" },
    });
    window.history.pushState({}, "", "/visit");
    renderApp();

    expect(
      await screen.findByRole("region", { name: "Welcome screen" }),
    ).toBeInTheDocument();
  });
});

describe("the welcome screen", () => {
  const WELCOME = { name: "Welcome screen" } as const;

  it("is never shown on a scanning station", async () => {
    signIn(makeUser({ username: "kim" }));
    stationPreference.write("Shelf");
    api.on(/\/api\/visit\/books/, {
      body: { items: [], total: 0, page: 1, page_size: 24 },
    });
    window.history.pushState({}, "", "/catalogue");
    renderApp();

    expect(
      await screen.findByText("This catalogue has nothing in it yet."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", WELCOME)).not.toBeInTheDocument();
  });

  it("is never shown to an anonymous browser on a published catalogue", async () => {
    stubFlags(true, true);
    stubCatalogue();
    renderApp();

    expect(
      await screen.findByRole("heading", { name: /Catalogue/ }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", WELCOME)).not.toBeInTheDocument();
  });
});

/** The public flags for an install of this mode, published or not. */
function stubFlags(library: boolean, published = false) {
  api.on("/api/settings/features", {
    body: {
      default_locale: "en",
      goodreads_lookup_enabled: false,
      library_mode: library,
      public_catalogue_published: published,
    },
  });
}

/**
 * Wait until the flags have answered and nothing is in flight, so an absent
 * door is absent with the flags read rather than before they arrived.
 */
async function flagsSettled(client: QueryClient) {
  await waitFor(() => {
    expect(api.lastCall("/api/settings/features")).toBeDefined();
    expect(client.isFetching()).toBe(0);
  });
}

/** An empty published listing, for the catalogue drawn on the catch all. */
function stubCatalogue() {
  api.on(/\/api\/public\/books/, {
    body: { items: [], total: 0, page: 1, page_size: 24 },
  });
}

describe("signed out on a library", () => {
  const STAFF_DOOR = { name: /Staff sign in/ };

  it("keeps the bare login page on a household", async () => {
    stubFlags(false);
    const client = createTestQueryClient();
    render(<CurrentApp queryClient={client} />);
    expect(
      await screen.findByRole("button", { name: "Sign In" }),
    ).toBeInTheDocument();
    await flagsSettled(client);
    expect(screen.queryByRole("button", STAFF_DOOR)).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Use this device another way" }),
    ).not.toBeInTheDocument();
  });

  it("draws the doors in place of the login page while nothing is published", async () => {
    stubFlags(true);
    window.history.pushState({}, "", "/login");
    renderApp();
    expect(await screen.findByRole("button", STAFF_DOOR)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Sign In" }),
    ).not.toBeInTheDocument();
  });

  it("draws the login form at /login on a library whose catalogue is published", async () => {
    stubFlags(true, true);
    window.history.pushState({}, "", "/login");
    const client = createTestQueryClient();
    render(<CurrentApp queryClient={client} />);
    expect(
      await screen.findByRole("link", { name: "Browse the public catalogue" }),
    ).toBeInTheDocument();
    await flagsSettled(client);
    expect(screen.getByRole("button", { name: "Sign In" })).toBeInTheDocument();
    expect(screen.queryByRole("button", STAFF_DOOR)).not.toBeInTheDocument();
  });

  it.each(["/", "/no-such-page"])(
    "draws the published catalogue at %s in place of the login page",
    async (path) => {
      stubFlags(true, true);
      stubCatalogue();
      window.history.pushState({}, "", path);
      renderApp();
      expect(
        await screen.findByRole("heading", { name: /Catalogue/ }),
      ).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "Sign In" }),
      ).not.toBeInTheDocument();
    },
  );

  it("opens the doors from the catalogue's set up link", async () => {
    stubFlags(true, true);
    stubCatalogue();
    renderApp();
    await userEvent
      .setup()
      .click(await screen.findByRole("link", { name: "Set up this device" }));
    expect(await screen.findByRole("button", STAFF_DOOR)).toBeInTheDocument();
  });

  it.each([
    ["a published", true],
    ["an unpublished", false],
  ])(
    "draws the doors on a direct load of /device on %s library",
    async (_, published) => {
      stubFlags(true, published);
      window.history.pushState({}, "", "/device");
      renderApp();
      expect(await screen.findByRole("button", STAFF_DOOR)).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "Sign In" }),
      ).not.toBeInTheDocument();
    },
  );

  it("keeps the login form at /device on a household", async () => {
    stubFlags(false);
    window.history.pushState({}, "", "/device");
    const client = createTestQueryClient();
    render(<CurrentApp queryClient={client} />);
    expect(
      await screen.findByRole("button", { name: "Sign In" }),
    ).toBeInTheDocument();
    await flagsSettled(client);
    expect(screen.queryByRole("button", STAFF_DOOR)).not.toBeInTheDocument();
  });

  it("returns a sign in from the catalogue to the page the reader was on", async () => {
    // Signed in, `/login` is the switch account form: a sign in that stayed
    // there would draw the form again over the session it just began.
    stubFlags(true, true);
    stubCatalogue();
    api.on("/auth/login", {
      body: {
        access_token: "t",
        token_type: "bearer",
        user: makeUser({ username: "kim" }),
      },
    });
    window.history.pushState({}, "", "/stats");
    renderApp();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("link", { name: "Sign in" }));
    await user.type(await screen.findByLabelText("Username"), "kim");
    await user.type(screen.getByLabelText("Password"), "password123");
    await user.click(screen.getByRole("button", { name: "Sign In" }));

    expect(await screen.findByRole("navigation")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/stats");
    // Waited for: the move to `/stats` is a transition, which keeps the form
    // up until the lazy stats page has loaded.
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: "Sign In" }),
      ).not.toBeInTheDocument(),
    );
  });

  it("never shows a station the doors", async () => {
    stubFlags(true);
    stationPreference.write("Shelf");
    renderApp();
    expect(await screen.findByText(/no longer works/)).toBeInTheDocument();
    expect(screen.queryByRole("button", STAFF_DOOR)).not.toBeInTheDocument();
  });

  it("never shows a Lectern the doors", async () => {
    stubFlags(true);
    lecternPreference.write("Hall");
    setLecternToken("lectern");
    api.on("/api/visit/pass", { status: 401, body: {} });
    api.on(/\/api\/visit\/books/, { status: 401, body: {} });
    window.history.pushState({}, "", "/login");
    renderApp();
    expect(await screen.findByText(/pass has ended/)).toBeInTheDocument();
    expect(screen.queryByRole("button", STAFF_DOOR)).not.toBeInTheDocument();
  });
});
