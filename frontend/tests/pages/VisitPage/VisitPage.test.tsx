/**
 * Tests for src/pages/VisitPage/VisitPage.tsx: the Lectern clears itself for
 * the next visitor once nobody has touched it for a while, and only then, and
 * keeps nothing a visitor searched once it clears or its pass ends; and its
 * welcome screen, shown on start and at each reset, left by the first touch
 * or key, which reaches nothing beneath it; and its legal pages, each in a
 * dialog, since a Lectern leaves its screen for no address.
 */

import { QueryClient } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { setLecternToken } from "../../../src/api/mutator";
import { IDLE_RESET_MS, LEGAL_ASKED_AGAIN_MS } from "../../../src/lib/visit";
import { DEBOUNCE_MS } from "../../../src/pages/components/SearchBar";
import VisitPage from "../../../src/pages/VisitPage";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
  api.on(/\/api\/visit\/books/, {
    body: { items: [], total: 0, page: 1, page_size: 24 },
  });
  api.on("/api/visit/pass", {
    body: { label: "Hall", ends_at: "2027-02-01T00:00:00Z" },
  });
  api.on("/api/welcome", { body: { images: [] } });
  api.on("/api/library/public", { body: { name: "Town Library" } });
  api.on("/api/visit/news", { body: [] });
  // The client reads the browser's own path, not the router's, to send the
  // Lectern's token and to read a 401 as its pass ending.
  window.history.pushState({}, "", "/visit");
  setLecternToken("lectern");
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});

/**
 * A client keeping what it fetched, as the app's does for its gcTime. A test
 * client's gcTime of 0 drops an entry once its screen unmounts, so a missing
 * clear would pass unseen.
 */
function keepingClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  });
}

/** Every cached answer's key, as text, so a typed search shows in it. */
function cachedKeys(client: QueryClient): string[] {
  return client
    .getQueryCache()
    .findAll()
    .map((query) => JSON.stringify(query.queryKey));
}

/** Every value both storages hold, as one text. */
function stored(): string {
  const values: string[] = [];
  for (const storage of [localStorage, sessionStorage])
    for (let at = 0; at < storage.length; at++)
      values.push(storage.getItem(storage.key(at) ?? "") ?? "");
  return values.join("\n");
}

const bookRequests = () =>
  api.calls.filter((call) => call.url.includes("/api/visit/books"));

/** Run `step` on a clock of its own; real timers are back before any request runs. */
function onFakeClock(step: () => void) {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  try {
    step();
  } finally {
    vi.useRealTimers();
  }
}

/** Type into the search box as a visitor does: a key, then the value. */
function type(box: HTMLElement, value: string) {
  fireEvent.keyDown(box, { key: value.at(-1) });
  fireEvent.change(box, { target: { value } });
}

describe("a Lectern left alone", () => {
  it("clears the search and a half typed field for the next visitor", async () => {
    const queryClient = keepingClient();
    renderWithProviders(<VisitPage joined />, { route: "/visit", queryClient });
    const box = await screen.findByRole("searchbox", {
      name: "Search the catalogue",
    });

    onFakeClock(() => {
      type(box, "dune");
      act(() => {
        vi.advanceTimersByTime(DEBOUNCE_MS);
      });
    });
    await waitFor(() => expect(bookRequests().at(-1)?.url).toContain("q=dune"));
    onFakeClock(() => {
      type(box, "pir");
      act(() => {
        vi.advanceTimersByTime(IDLE_RESET_MS);
      });
    });

    const cleared = await screen.findByRole("searchbox", {
      name: "Search the catalogue",
    });
    expect(cleared).toHaveValue("");
    await waitFor(() => expect(bookRequests().at(-1)?.url).not.toContain("q="));
    expect(cachedKeys(queryClient).join()).not.toMatch(/dune|pir/);
    expect(stored()).not.toMatch(/dune|pir/);
  });

  it("is not cleared when nobody touched it", async () => {
    renderWithProviders(<VisitPage joined />, { route: "/visit" });
    await waitFor(() => expect(bookRequests()).toHaveLength(1));

    onFakeClock(() => {
      act(() => {
        vi.advanceTimersByTime(IDLE_RESET_MS);
      });
    });

    await act(async () => {});
    expect(bookRequests()).toHaveLength(1);
  });
});

describe("a Lectern whose pass ended", () => {
  it("keeps nothing a visitor searched, in the cache or in storage", async () => {
    const queryClient = keepingClient();
    renderWithProviders(<VisitPage joined />, { route: "/visit", queryClient });
    const box = await screen.findByRole("searchbox", {
      name: "Search the catalogue",
    });
    await waitFor(() => expect(cachedKeys(queryClient)).not.toEqual([]));
    api.on(/\/api\/visit\/books.*q=dune/, { status: 401, body: {} });

    onFakeClock(() => {
      type(box, "dune");
      act(() => {
        vi.advanceTimersByTime(DEBOUNCE_MS);
      });
    });

    expect(await screen.findByText(/pass has ended/)).toBeInTheDocument();
    expect(cachedKeys(queryClient)).toEqual([]);
    expect(stored()).not.toMatch(/dune|lectern/);
  });
});

const WELCOME = { name: "Welcome screen" } as const;

const welcomeShown = () => screen.queryByRole("region", WELCOME) !== null;

const welcomeReads = () =>
  api.calls.filter((call) => call.url.endsWith("/api/welcome"));

describe("a Lectern's welcome screen", () => {
  it("is shown on start", async () => {
    renderWithProviders(<VisitPage joined />, { route: "/visit" });

    expect(await screen.findByRole("region", WELCOME)).toBeInTheDocument();
  });

  it("is shown at the reset and not before, over a search already cleared, and read afresh", async () => {
    renderWithProviders(<VisitPage joined />, { route: "/visit" });
    await screen.findByRole("region", WELCOME);
    fireEvent.pointerDown(document.body);
    const box = await screen.findByRole("searchbox", {
      name: "Search the catalogue",
    });
    expect(welcomeShown()).toBe(false);
    await waitFor(() => expect(welcomeReads()).toHaveLength(1));

    const seen: { welcome: boolean; search: string }[] = [];
    const look = () =>
      seen.push({
        welcome: welcomeShown(),
        search: (
          screen.getByRole("searchbox", {
            name: "Search the catalogue",
          }) as HTMLInputElement
        ).value,
      });
    onFakeClock(() => {
      type(box, "dune");
      act(() => {
        vi.advanceTimersByTime(IDLE_RESET_MS - 1);
      });
      look();
      act(() => {
        vi.advanceTimersByTime(1);
      });
      look();
    });

    expect(seen).toEqual([
      { welcome: false, search: "dune" },
      { welcome: true, search: "" },
    ]);
    await waitFor(() => expect(welcomeReads()).toHaveLength(2));
  });

  it.each([
    ["touch", "pointerdown", fireEvent.pointerDown],
    ["key", "keydown", fireEvent.keyDown],
  ] as const)(
    "leaves on the first %s, which reaches nothing beneath it",
    async (_input, kind, fire) => {
      renderWithProviders(<VisitPage joined />, { route: "/visit" });
      await screen.findByRole("region", WELCOME);
      const box = await screen.findByRole("searchbox", {
        name: "Search the catalogue",
      });
      const reached: string[] = [];
      for (const name of [kind, "click"])
        box.addEventListener(name, () => reached.push(name));

      fire(box, { key: "d" });
      // A touch ends in a click on whatever it uncovered.
      fireEvent.click(box);

      expect(welcomeShown()).toBe(false);
      expect(reached).toEqual(kind === "pointerdown" ? [] : ["click"]);
    },
  );

  it("lets every touch, key and wheel through once awake", async () => {
    renderWithProviders(<VisitPage joined />, { route: "/visit" });
    await screen.findByRole("region", WELCOME);
    const box = await screen.findByRole("searchbox", {
      name: "Search the catalogue",
    });
    fireEvent.pointerDown(box);
    fireEvent.click(box);
    const reached: string[] = [];
    for (const name of ["pointerdown", "click", "keydown", "wheel"])
      box.addEventListener(name, () => reached.push(name));

    fireEvent.pointerDown(box);
    fireEvent.click(box);
    fireEvent.keyDown(box, { key: "d" });
    fireEvent.wheel(box);

    expect(reached).toEqual(["pointerdown", "click", "keydown", "wheel"]);
  });

  it.each([
    ["a swipe the browser took over", fireEvent.pointerCancel],
    ["a key", fireEvent.keyDown],
  ] as const)(
    "swallows no click after a waking touch ended by %s",
    async (_end, end) => {
      renderWithProviders(<VisitPage joined />, { route: "/visit" });
      await screen.findByRole("region", WELCOME);
      const box = await screen.findByRole("searchbox", {
        name: "Search the catalogue",
      });
      fireEvent.pointerDown(box);
      const reached: string[] = [];
      box.addEventListener("click", () => reached.push("click"));

      end(box, { key: "Enter" });
      fireEvent.click(box);

      expect(reached).toEqual(["click"]);
    },
  );

  it.each([
    ["touch", fireEvent.pointerDown],
    ["key", fireEvent.keyDown],
  ] as const)(
    "puts the visitor in the search box after the first %s",
    async (_input, fire) => {
      renderWithProviders(<VisitPage joined />, { route: "/visit" });
      await screen.findByRole("region", WELCOME);

      fire(document.body, { key: "Enter" });

      await waitFor(() =>
        expect(
          screen.getByRole("searchbox", { name: "Search the catalogue" }),
        ).toHaveFocus(),
      );
    },
  );

  it("draws the template where its read fails, never an error", async () => {
    api.on("/api/welcome", { status: 500, body: { detail: "down" } });
    renderWithProviders(<VisitPage joined />, { route: "/visit" });
    const welcome = await screen.findByRole("region", WELCOME);
    await waitFor(() => expect(welcomeReads()).toHaveLength(1));
    await act(async () => {});

    expect(
      await within(welcome).findByText("Town Library"),
    ).toBeInTheDocument();
    expect(welcome.querySelector("img")).toBeNull();
    expect(within(welcome).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("is never shown to a browser that is not a Lectern", async () => {
    localStorage.removeItem("endpaper.lectern-token");
    renderWithProviders(<VisitPage joined={false} />, { route: "/visit" });

    expect(
      await screen.findByText(/This computer is not a Lectern/),
    ).toBeInTheDocument();
    expect(welcomeShown()).toBe(false);
  });
});

describe("a Lectern's news", () => {
  it("shows above the catalogue what the Lectern's own route answers", async () => {
    api.on("/api/visit/news", {
      body: [
        {
          id: 2,
          title: "Reading club",
          body: "Thursdays at six.",
          published_at: "2026-12-01T09:00:00Z",
        },
      ],
    });
    renderWithProviders(<VisitPage joined />, { route: "/visit" });
    await screen.findByRole("region", WELCOME);
    fireEvent.pointerDown(document.body);

    const news = await screen.findByRole("region", {
      name: "News from the library",
    });
    expect(within(news).getByText("Reading club")).toBeInTheDocument();
    expect(api.calls.some((call) => call.url.includes("/api/public/"))).toBe(
      false,
    );
  });

  it("shows markup an admin typed as text, never as markup", async () => {
    api.on("/api/visit/news", {
      body: [
        {
          id: 3,
          title: "<b>Reading club</b>",
          body: "<img src=x onerror=alert(1)><script>alert(2)</script>",
          published_at: "2026-12-01T09:00:00Z",
        },
      ],
    });
    renderWithProviders(<VisitPage joined />, { route: "/visit" });
    await screen.findByRole("region", WELCOME);
    fireEvent.pointerDown(document.body);

    const news = await screen.findByRole("region", {
      name: "News from the library",
    });
    expect(news).toHaveTextContent("<b>Reading club</b>");
    expect(news).toHaveTextContent(
      "<img src=x onerror=alert(1)><script>alert(2)</script>",
    );
    expect(news.querySelector("b, img, script")).toBeNull();
  });
});

describe("a Lectern's legal pages", () => {
  it("open in a dialog, a hosted one naming its address unlinked", async () => {
    api.on("/api/library/legal/public", {
      body: {
        address: "Town Library",
        imprint: { text: "Run by [the town](https://town.example).", link: "" },
        privacy: { text: "", link: "https://town.example/privacy" },
      },
    });
    renderWithProviders(<VisitPage joined />, { route: "/visit" });
    await screen.findByRole("region", WELCOME);
    fireEvent.pointerDown(document.body);

    // A tap of its own: the click ending the waking touch is swallowed.
    const privacy = await screen.findByRole("button", {
      name: "Privacy notice",
    });
    fireEvent.pointerDown(privacy);
    fireEvent.click(privacy);
    const dialog = await screen.findByRole("dialog", {
      name: "Privacy notice",
    });

    expect(dialog).toHaveTextContent(
      "This page is published at https://town.example/privacy.",
    );
    expect(screen.queryAllByRole("link")).toEqual([]);
  });
});

describe("a Lectern's legal read refused once", () => {
  it("is asked again, so the links come back within the pass", async () => {
    const legalReads = () =>
      api.calls.filter((call) => call.url.includes("/api/library/legal"));
    api.on("/api/library/legal/public", { status: 429, body: {} });
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    try {
      renderWithProviders(<VisitPage joined />, { route: "/visit" });
      await vi.waitFor(() => expect(legalReads()).toHaveLength(1));
      api.on("/api/library/legal/public", {
        body: { imprint: { text: "The town", link: "" } },
      });
      // Stepped until the second read goes out: the interval starts only
      // once the refusal has reached the query.
      await vi.waitFor(async () => {
        await act(() => vi.advanceTimersByTimeAsync(LEGAL_ASKED_AGAIN_MS));
        expect(legalReads()).toHaveLength(2);
      });
    } finally {
      vi.useRealTimers();
    }
    await screen.findByRole("region", WELCOME);
    // The touch ends in its click, as a real one does. A waking touch leaves
    // a capture listener on `document` until that click, and it outlives the
    // file: under `isolate: false` it swallowed the next file's first click.
    fireEvent.pointerDown(document.body);
    fireEvent.click(document.body);

    expect(
      await screen.findByRole("button", { name: "Imprint" }),
    ).toBeInTheDocument();
    expect(legalReads()).toHaveLength(2);
  });
});
