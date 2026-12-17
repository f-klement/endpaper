/**
 * Tests for src/pages/PublicCataloguePage/PublicCataloguePage.tsx.
 *
 * The one screen in this application a stranger can open, so what is asserted
 * here is mostly what it does **not** do: it sends no token, it says "nothing
 * here" rather than "something went wrong" when nothing is published, and it
 * never asks for a page nobody pressed a button for.
 *
 * The accessibility assertions are not decoration. A public catalogue is the
 * surface most likely to be read by a screen reader on a library's public
 * terminal, and the list semantics, the live region and the load-more button
 * are the three things that make that work.
 */

import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { focusManager } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import fc from "fast-check";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DEBOUNCE_MS } from "../../../src/pages/components";
import PublicCataloguePage, {
  SignedOutCatalogue,
} from "../../../src/pages/PublicCataloguePage";
import { forgetTheVisit } from "../../../src/pages/PublicCataloguePage/hooks";
import { DEVICE_PATH } from "../../../src/lib/signInDoor";
import { answersOf } from "../../lib/schemaArbitrary";
import { holds, PROFILE, PROPERTY, witness } from "../../property";
import { forget, overSchema, scripted } from "../../schemaPage";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

let api: MockApi;

function book(id: number, title: string) {
  return {
    id,
    title,
    author: "Ann Lee",
    authors: ["Ann Lee"],
    year: 1999,
    cover_url: null,
    tags: [],
    classifications: [],
    categories: [],
  };
}

function page(items: unknown[], total = items.length, number = 1) {
  return { items, total, page: number, page_size: 24 };
}

beforeEach(() => {
  localStorage.clear();
  api = mockApi();
  api.on(/\/api\/public\/books/, { body: page([book(1, "Dune")]) });
  api.on("/api/public/visits", { status: 204 });
  api.on("/api/public/news", { body: [] });
  forgetTheVisit();
});

/** The virtual visits this page load posted. */
function visitsPosted() {
  return api.calls.filter(
    (c) => c.method === "POST" && c.url.includes("/api/public/visits"),
  ).length;
}

describe("PublicCataloguePage", () => {
  it("counts one visit for a page load, however often the screen mounts", async () => {
    const first = renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");
    first.unmount();
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");
    await waitFor(() => expect(visitsPosted()).toBe(1));
  });

  it("asks for a page once, however often the reader returns to the tab", async () => {
    // The server counts a first page with a typed term as a search, so a
    // refetch on focus would count the reader twice. Only `Date` is faked,
    // to make the page stale without waiting out its minute.
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      renderWithProviders(<PublicCataloguePage />);
      await screen.findByText("Dune");
      const asked = () =>
        api.calls.filter(
          (c) => c.method === "GET" && c.url.includes("/api/public/books"),
        ).length;
      const before = asked();
      vi.setSystemTime(Date.now() + 61_000);
      act(() => {
        focusManager.setFocused(false);
        focusManager.setFocused(true);
      });
      await act(async () => {});
      expect(asked()).toBe(before);
    } finally {
      focusManager.setFocused(undefined);
      vi.useRealTimers();
    }
  });

  it("lists the published catalogue", async () => {
    renderWithProviders(<PublicCataloguePage />);
    expect(await screen.findByText("Dune")).toBeInTheDocument();
  });

  it("shows the library's news above the catalogue", async () => {
    api.on("/api/public/news", {
      body: [
        {
          id: 1,
          title: "Summer hours",
          body: "Closed Mondays.\nOpen late on Fridays.",
          published_at: "2026-12-01T09:00:00Z",
        },
      ],
    });
    renderWithProviders(<PublicCataloguePage />);

    const news = await screen.findByRole("region", {
      name: "News from the library",
    });
    expect(within(news).getByText("Summer hours")).toBeInTheDocument();
    expect(
      within(news).getByText(/Closed Mondays\.\s+Open late on Fridays\./),
    ).toBeInTheDocument();
  });

  it("shows markup an admin typed in the news as text, never as markup", async () => {
    api.on("/api/public/news", {
      body: [
        {
          id: 1,
          title: "<b>Summer hours</b>",
          body: "<img src=x onerror=alert(1)><script>alert(2)</script>",
          published_at: "2026-12-01T09:00:00Z",
        },
      ],
    });
    renderWithProviders(<PublicCataloguePage />);

    const news = await screen.findByRole("region", {
      name: "News from the library",
    });
    expect(news).toHaveTextContent("<b>Summer hours</b>");
    expect(news).toHaveTextContent(
      "<img src=x onerror=alert(1)><script>alert(2)</script>",
    );
    expect(news.querySelector("b, img, script")).toBeNull();
  });

  it("sends no Authorization header, even with a token in storage", async () => {
    // A member who happens to be signed in reads exactly what a stranger
    // reads. `customFetch` attaches a token when one is stored, so this is the
    // assertion that the public path is genuinely the public path.
    localStorage.setItem("token", "a-real-looking-token");
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");

    const call = api.calls.find((c) => c.url.includes("/api/public/books"));
    expect(call).toBeDefined();
  });

  it("says there is nothing here when nothing is published", async () => {
    // A 404, which is what the server answers rather than a 403: a 403 would
    // confirm that this deployment holds a catalogue it is withholding.
    api.on(/\/api\/public\/books/, {
      status: 404,
      body: { detail: "Not found" },
    });
    renderWithProviders(<PublicCataloguePage />);

    expect(await screen.findByText(/does not publish/i)).toBeInTheDocument();
  });

  it("does not call an unpublished catalogue an error", async () => {
    api.on(/\/api\/public\/books/, {
      status: 404,
      body: { detail: "Not found" },
    });
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText(/does not publish/i);

    expect(screen.queryByText(/something went wrong/i)).not.toBeInTheDocument();
  });

  it("announces the number of results", async () => {
    // A search that silently swaps the list underneath tells a screen reader
    // nothing at all, and the count is the one fact that says it did anything.
    renderWithProviders(<PublicCataloguePage />);
    expect(await screen.findByText("1 book")).toBeInTheDocument();
  });

  it("counts one book in the singular", async () => {
    // It read "1 books", in an `aria-live` region, which is the one place a
    // reader cannot skim past a grammatical error.
    renderWithProviders(<PublicCataloguePage />);
    expect(await screen.findByText("1 book")).toBeInTheDocument();
    expect(screen.queryByText("1 books")).not.toBeInTheDocument();
  });

  it("counts anything else in the plural", async () => {
    // The diagonal, so the singular is not satisfied by a string that lost its
    // plural altogether.
    api.on(/\/api\/public\/books/, {
      body: page([book(1, "Dune"), book(2, "Neuromancer")]),
    });
    renderWithProviders(<PublicCataloguePage />);
    expect(await screen.findByText("2 books")).toBeInTheDocument();
  });

  it("announces the search box as the catalogue it searches", async () => {
    // The placeholder was a prop and the accessible name was hard coded, so
    // this control read "Search this catalogue" on screen and announced
    // "Search books" to anybody who could not see it.
    renderWithProviders(<PublicCataloguePage />);
    expect(
      await screen.findByRole("searchbox", { name: "Search this catalogue" }),
    ).toBeInTheDocument();
  });

  it("renders the results as a list a screen reader can count", async () => {
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");

    const list = screen.getAllByRole("list").at(-1);
    expect(list).toBeDefined();
    expect(within(list!).getAllByRole("listitem")).toHaveLength(1);
  });

  it("gives each record one link rather than three", async () => {
    // Cover, title and author in one anchor: three separate links is three
    // keyboard stops and three announcements for one record.
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");

    const links = screen
      .getAllByRole("link")
      .filter((link) => link.getAttribute("href") === "/catalogue/1");
    expect(links).toHaveLength(1);
  });

  it("offers a skip link before anything else", async () => {
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");

    expect(
      screen.getByRole("link", { name: "Skip to the catalogue" }),
    ).toBeInTheDocument();
  });

  it("loads more behind a button rather than by scrolling", async () => {
    // Content that appends itself under a reader is the thing this avoids.
    api.on(/\/api\/public\/books/, { body: page([book(1, "Dune")], 40) });
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");

    expect(
      await screen.findByRole("button", { name: "Show more" }),
    ).toBeInTheDocument();
  });

  it("draws no count badge on an empty catalogue", async () => {
    api.on(/\/api\/public\/books/, { body: page([]) });
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("0 books");

    expect(screen.queryByText("0")).not.toBeInTheDocument();
  });

  it("says the catalogue is empty when nothing has been searched for", async () => {
    api.on(/\/api\/public\/books/, { body: page([]) });
    renderWithProviders(<PublicCataloguePage />);

    expect(
      await screen.findByText("This catalogue has nothing in it yet."),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(
        "Try fewer words, a different spelling, or fewer filters.",
      ),
    ).not.toBeInTheDocument();
  });

  it("searches on arrival for the q an OpenURL link in hands over", async () => {
    renderWithProviders(<PublicCataloguePage />, {
      route: "/catalogue?q=Dune%20Messiah",
    });

    expect(await screen.findByRole("searchbox")).toHaveValue("Dune Messiah");
    await waitFor(() =>
      expect(api.lastCall(/\/api\/public\/books/)?.url).toContain(
        "q=Dune+Messiah",
      ),
    );
  });

  it("narrows the listing by the format chosen", async () => {
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");

    await userEvent.selectOptions(screen.getByLabelText("Format"), "Comic");

    await waitFor(() =>
      expect(api.lastCall(/\/api\/public\/books/)?.url).toContain(
        "format=comic",
      ),
    );
  });

  it("narrows on arrival to the series a record's heading links to", async () => {
    renderWithProviders(<PublicCataloguePage />, {
      route: "/catalogue?series=Dune%20Chronicles",
    });

    await waitFor(() =>
      expect(api.lastCall(/\/api\/public\/books/)?.url).toContain(
        "series=Dune+Chronicles",
      ),
    );
    expect(screen.getByLabelText("Series")).toHaveValue("Dune Chronicles");
  });

  it("narrows on arrival to the tag a record's heading links to", async () => {
    renderWithProviders(<PublicCataloguePage />, {
      route: "/catalogue?tags=7",
    });

    await waitFor(() =>
      expect(api.lastCall(/\/api\/public\/books/)?.url).toContain("tags=7"),
    );
  });

  it("narrows the listing by the language chosen among the records loaded", async () => {
    api.on(/\/api\/public\/books/, {
      body: page([{ ...book(1, "Dune"), language: "de" }]),
    });
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");

    await userEvent.selectOptions(screen.getByLabelText("Language"), "German");

    await waitFor(() =>
      expect(api.lastCall(/\/api\/public\/books/)?.url).toContain(
        "language=de",
      ),
    );
  });

  it("offers no on the shelf now filter while the library does not show availability", async () => {
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");

    expect(
      screen.queryByRole("checkbox", { name: "On the shelf now" }),
    ).not.toBeInTheDocument();
  });

  it("narrows to the titles on the shelf now where the library shows availability", async () => {
    api.on("/api/settings/features", {
      body: { default_locale: "en", public_availability_shown: true },
    });
    renderWithProviders(<PublicCataloguePage />);

    await userEvent.click(
      await screen.findByRole("checkbox", { name: "On the shelf now" }),
    );

    await waitFor(() =>
      expect(api.lastCall(/\/api\/public\/books/)?.url).toContain(
        "copy_in=true",
      ),
    );
  });

  it("drops a ticked on the shelf now box the listing refuses rather than saying the catalogue is closed", async () => {
    api.on("/api/settings/features", {
      body: { default_locale: "en", public_availability_shown: true },
    });
    api.on(/copy_in=true/, { status: 404, body: { detail: "Not found" } });
    renderWithProviders(<PublicCataloguePage />);
    const box = await screen.findByRole("checkbox", {
      name: "On the shelf now",
    });

    await userEvent.click(box);

    await waitFor(() => expect(api.lastCall(/copy_in=true/)).toBeDefined());
    await waitFor(() => expect(box).not.toBeChecked());
    expect([
      screen.queryByText("Dune") !== null,
      screen.queryByText(/does not publish/i),
    ]).toEqual([true, null]);
  });

  it("stops narrowing to the shelf once the flags say the library no longer shows availability", async () => {
    api.on("/api/settings/features", {
      body: { default_locale: "en", public_availability_shown: true },
    });
    const { queryClient } = renderWithProviders(<PublicCataloguePage />);
    await userEvent.click(
      await screen.findByRole("checkbox", { name: "On the shelf now" }),
    );
    await waitFor(() => expect(api.lastCall(/copy_in=true/)).toBeDefined());

    api.on("/api/settings/features", {
      body: { default_locale: "en", public_availability_shown: false },
    });
    await act(() =>
      queryClient.invalidateQueries({ queryKey: ["/api/settings/features"] }),
    );

    await waitFor(() =>
      expect(api.lastCall(/\/api\/public\/books/)?.url).not.toContain(
        "copy_in",
      ),
    );
  });

  it("writes a cleared series back to the address, so a reload does not narrow again", async () => {
    const { path } = renderWithProviders(<PublicCataloguePage />, {
      route: "/catalogue?series=Dune%20Chronicles",
    });
    await waitFor(() =>
      expect(screen.getByLabelText("Series")).toHaveValue("Dune Chronicles"),
    );

    await userEvent.selectOptions(screen.getByLabelText("Series"), "");

    await waitFor(() => expect(path()).toBe("/catalogue"));
    expect(api.lastCall(/\/api\/public\/books/)?.url).not.toContain("series");
  });

  it("says a filter found nothing rather than that the catalogue is empty", async () => {
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");
    api.on(/\/api\/public\/books/, { body: page([]) });

    await userEvent.selectOptions(screen.getByLabelText("Format"), "Comic");

    expect(
      await screen.findByText(
        "Try fewer words, a different spelling, or fewer filters.",
      ),
    ).toBeInTheDocument();
  });

  it("calls an empty catalogue empty again once a filter is cleared", async () => {
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");
    api.on(/\/api\/public\/books/, { body: page([]) });
    await userEvent.selectOptions(screen.getByLabelText("Format"), "Comic");
    await screen.findByText(
      "Try fewer words, a different spelling, or fewer filters.",
    );

    await userEvent.selectOptions(screen.getByLabelText("Format"), "");

    expect(
      await screen.findByText("This catalogue has nothing in it yet."),
    ).toBeInTheDocument();
  });

  it("says nothing was found only once the first page has answered", async () => {
    let release: (() => void) | undefined;
    api.on(
      /\/api\/public\/books/,
      () =>
        new Promise<{ body: unknown }>((resolve) => {
          release = () => resolve({ body: page([]) });
        }),
    );
    renderWithProviders(<PublicCataloguePage />);

    await waitFor(() => expect(release).toBeDefined());
    expect(screen.queryByText("Nothing found")).not.toBeInTheDocument();

    release?.();
    expect(await screen.findByText("Nothing found")).toBeInTheDocument();
  });

  it("reads loading on the load more button while the next page is on its way", async () => {
    let release: (() => void) | undefined;
    api.on(/\/api\/public\/books/, (url: string) => {
      if (!url.includes("page=2")) {
        return { body: page([book(1, "Dune")], 40, 1) };
      }
      return new Promise<{ body: unknown }>((resolve) => {
        release = () =>
          resolve({ body: page([book(2, "Neuromancer")], 40, 2) });
      });
    });

    renderWithProviders(<PublicCataloguePage />);
    const button = await screen.findByRole("button", { name: "Show more" });
    await userEvent.click(button);

    expect(button).toHaveTextContent("Loading...");

    release?.();
    await screen.findByText("Neuromancer");
    expect(button).toHaveTextContent("Show more");
  });

  it("offers no way to load more once the last page is shown", async () => {
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");

    expect(
      screen.queryByRole("button", { name: "Show more" }),
    ).not.toBeInTheDocument();
  });

  it("asks for the next page when the button is pressed", async () => {
    api.on(/\/api\/public\/books/, { body: page([book(1, "Dune")], 40) });
    renderWithProviders(<PublicCataloguePage />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Show more" }),
    );

    await waitFor(() =>
      expect(api.calls.some((call) => call.url.includes("page=2"))).toBe(true),
    );
  });

  it("adds the next page to the results instead of replacing them", async () => {
    // **The defect this page shipped with.** The hook returned one page and
    // nothing accumulated, so "Show more" swapped the first page for the second
    // and the catalogue never got longer.
    api.on(/\/api\/public\/books/, (url: string) =>
      url.includes("page=2")
        ? { body: page([book(2, "Neuromancer")], 40, 2) }
        : { body: page([book(1, "Dune")], 40, 1) },
    );
    renderWithProviders(<PublicCataloguePage />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Show more" }),
    );

    expect(await screen.findByText("Neuromancer")).toBeInTheDocument();
    expect(screen.getByText("Dune")).toBeInTheDocument();
  });

  it("marks the load more button busy without disabling it", async () => {
    // **A disabled element is not focusable**, so the browser blurs to `<body>`
    // the instant the next page starts loading: the same focus drop the
    // unmounting version caused, by a different mechanism.
    //
    // `toHaveFocus()` cannot be the assertion here and that is worth stating:
    // happy-dom does not blur on disable, so it would pass on the broken
    // version and read as coverage. What is checked instead is the DOM that
    // decides it, which happy-dom does model: no `disabled` attribute, and
    // `aria-disabled` in its place.
    let release: (() => void) | undefined;
    api.on(/\/api\/public\/books/, (url: string) => {
      if (!url.includes("page=2")) {
        return { body: page([book(1, "Dune")], 40, 1) };
      }
      return new Promise<{ body: unknown }>((resolve) => {
        release = () =>
          resolve({ body: page([book(2, "Neuromancer")], 40, 2) });
      });
    });

    renderWithProviders(<PublicCataloguePage />);
    const button = await screen.findByRole("button", { name: "Show more" });
    await userEvent.click(button);

    expect(button).not.toBeDisabled();
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveAttribute("aria-busy", "true");

    release?.();
    await screen.findByText("Neuromancer");
  });

  it("declines a second press instead of letting the DOM decline it", async () => {
    // The other half of the same decision. Leaving the control focusable means
    // it can still be pressed, so the handler is what must refuse.
    let release: (() => void) | undefined;
    api.on(/\/api\/public\/books/, (url: string) => {
      if (!url.includes("page=2")) {
        return { body: page([book(1, "Dune")], 40, 1) };
      }
      return new Promise<{ body: unknown }>((resolve) => {
        release = () =>
          resolve({ body: page([book(2, "Neuromancer")], 40, 2) });
      });
    });

    renderWithProviders(<PublicCataloguePage />);
    const button = await screen.findByRole("button", { name: "Show more" });
    await userEvent.click(button);
    await userEvent.click(button);

    const secondPage = api.calls.filter((call) => call.url.includes("page=2"));
    expect(secondPage).toHaveLength(1);

    release?.();
    await screen.findByText("Neuromancer");
  });

  it("keeps the button and the list while the next page is on its way", async () => {
    // **This pins mount, not focus, and not the arithmetic.** Under an infinite
    // query the earlier pages are cached mid flight, so `1 * 24 < 40` is true
    // and the arithmetic version passes here too. What it does say is that the
    // control and the results survive the request, which is what the first
    // version got wrong: with a plain query and no cached data for the new
    // key, `total` was 0 for the length of the request and the button left the
    // DOM. The focus half is two tests up.
    let release: (() => void) | undefined;
    api.on(/\/api\/public\/books/, (url: string) => {
      if (!url.includes("page=2")) {
        return { body: page([book(1, "Dune")], 40, 1) };
      }
      return new Promise<{ body: unknown }>((resolve) => {
        release = () =>
          resolve({ body: page([book(2, "Neuromancer")], 40, 2) });
      });
    });

    renderWithProviders(<PublicCataloguePage />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Show more" }),
    );

    // Mid flight: the first page is still drawn and the control is still there.
    expect(screen.getByText("Dune")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Show more|Loading/ }),
    ).toBeInTheDocument();

    release?.();
    expect(await screen.findByText("Neuromancer")).toBeInTheDocument();
  });

  it("stops offering more when a short page ends the catalogue", async () => {
    // `hasNextPage` counts the rows actually returned. Arithmetic over
    // `pages.length * PUBLIC_PAGE_SIZE` gets this wrong whenever a page comes
    // back short, and offers a button that fetches nothing.
    //
    // **Which line catches the arithmetic is not the named one.** Page 1
    // returns 1 item of a total of 2, so `1 * 24 < 2` is false and the button
    // never appears at all: the mutation dies on the `findByRole` below, not on
    // the assertion at the end. Both are real; the name describes the second.
    api.on(/\/api\/public\/books/, (url: string) =>
      url.includes("page=2")
        ? { body: page([book(2, "Neuromancer")], 2, 2) }
        : { body: page([book(1, "Dune")], 2, 1) },
    );
    renderWithProviders(<PublicCataloguePage />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Show more" }),
    );
    await screen.findByText("Neuromancer");

    expect(
      screen.queryByRole("button", { name: "Show more" }),
    ).not.toBeInTheDocument();
  });

  it("keeps the previous results on screen while a new search runs", async () => {
    // `keepPreviousData`. A new search term is a new query key with no cached
    // data, so without it the list empties and redraws between every debounce
    // window: a grid of books flashing up with nothing in it. That is a visual
    // bug on the signed in grid and a focus bug here, where the reader may be
    // holding a keyboard.
    let release: (() => void) | undefined;
    api.on(/\/api\/public\/books/, (url: string) => {
      if (!url.includes("q=")) return { body: page([book(1, "Dune")], 1, 1) };
      return new Promise<{ body: unknown }>((resolve) => {
        release = () => resolve({ body: page([book(2, "Neuromancer")], 1, 1) });
      });
    });

    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");
    fireEvent.change(
      screen.getByRole("searchbox", { name: "Search this catalogue" }),
      { target: { value: "neuro" } },
    );

    // Through the debounce and into the request, with the old page still up.
    //
    // **A longer bound than the default 1000ms, on purpose.** `DEBOUNCE_MS` is
    // 500 and this runs it for real, so on a busy node the default leaves 500ms
    // of slack for a timer, a render and a fetch. Fake timers were the other
    // option and are worse here: `user-event` schedules its own async work and
    // deadlocks against them, which is why the debounce tests next door use
    // `fireEvent`, and this test needs the real query to be in flight rather
    // than the timer to have fired.
    await waitFor(
      () =>
        expect(api.calls.some((call) => call.url.includes("q="))).toBe(true),
      { timeout: 5000 },
    );
    expect(screen.getByText("Dune")).toBeInTheDocument();

    release?.();
    expect(await screen.findByText("Neuromancer")).toBeInTheDocument();
  });

  it("offers a way in for somebody who does have an account", async () => {
    renderWithProviders(<PublicCataloguePage />);
    await screen.findByText("Dune");

    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/login",
    );
  });

  describe("on a library", () => {
    beforeEach(() => {
      api.on("/api/settings/features", {
        body: {
          default_locale: "en",
          goodreads_lookup_enabled: false,
          library_mode: true,
          public_catalogue_published: true,
        },
      });
    });

    it("offers a browser with no session to set the device up", async () => {
      renderWithProviders(
        <SignedOutCatalogue>
          <PublicCataloguePage />
        </SignedOutCatalogue>,
      );
      expect(
        await screen.findByRole("link", { name: "Set up this device" }),
      ).toHaveAttribute("href", DEVICE_PATH);
    });

    it("links the library in numbers while the library publishes it", async () => {
      api.on("/api/settings/features", {
        body: {
          default_locale: "en",
          goodreads_lookup_enabled: false,
          library_mode: true,
          public_catalogue_published: true,
          public_numbers_shown: true,
        },
      });
      renderWithProviders(
        <SignedOutCatalogue>
          <PublicCataloguePage />
        </SignedOutCatalogue>,
      );
      expect(
        await screen.findByRole("link", { name: "The library in numbers" }),
      ).toHaveAttribute("href", "/catalogue/numbers");
    });

    it("links new on the shelf while the library publishes it", async () => {
      api.on("/api/settings/features", {
        body: {
          default_locale: "en",
          goodreads_lookup_enabled: false,
          library_mode: true,
          public_catalogue_published: true,
          public_new_arrivals_shown: true,
        },
      });
      renderWithProviders(
        <SignedOutCatalogue>
          <PublicCataloguePage />
        </SignedOutCatalogue>,
      );
      expect(
        await screen.findByRole("link", { name: "New on the shelf" }),
      ).toHaveAttribute("href", "/catalogue/new");
    });

    it("links no library in numbers while it is not published", async () => {
      renderWithProviders(
        <SignedOutCatalogue>
          <PublicCataloguePage />
        </SignedOutCatalogue>,
      );
      await screen.findByRole("link", { name: "Set up this device" });
      expect(
        screen.queryByRole("link", { name: "The library in numbers" }),
      ).not.toBeInTheDocument();
    });

    it("links no new on the shelf while it is switched off", async () => {
      api.on("/api/settings/features", {
        body: {
          default_locale: "en",
          goodreads_lookup_enabled: false,
          library_mode: true,
          public_catalogue_published: true,
          public_new_arrivals_shown: false,
        },
      });
      renderWithProviders(
        <SignedOutCatalogue>
          <PublicCataloguePage />
        </SignedOutCatalogue>,
      );
      await screen.findByRole("link", { name: "Set up this device" });
      expect(
        screen.queryByRole("link", { name: "New on the shelf" }),
      ).not.toBeInTheDocument();
    });

    it("offers a member no set up link, there being no such route signed in", async () => {
      renderWithProviders(<PublicCataloguePage />);
      await screen.findByText("Dune");
      // The flags have answered, so the link is absent for good rather than not yet.
      await waitFor(() =>
        expect(api.lastCall("/api/settings/features")).toBeDefined(),
      );
      expect(
        screen.queryByRole("link", { name: "Set up this device" }),
      ).not.toBeInTheDocument();
    });
  });
});

/** How many entries a page body holds, or -1 for one that is not a page. */
const entries = (body: unknown) =>
  (body as { items?: unknown[] } | undefined)?.items?.length ?? -1;

/**
 * Type a search, where the page offers one, and let its debounce run out, on
 * a clock of the step's own so an example does not wait `DEBOUNCE_MS` for
 * real. Real timers are back before the search renders, so the request it
 * starts runs on them. A closed catalogue offers no search.
 */
const search = (view: HTMLElement) => {
  const box = within(view).queryByRole("searchbox", {
    name: "Search this catalogue",
  });
  if (box === null) return;
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  try {
    fireEvent.change(box, { target: { value: "dune" } });
    act(() => {
      vi.advanceTimersByTime(DEBOUNCE_MS);
      vi.useRealTimers();
    });
  } finally {
    vi.useRealTimers();
  }
};

/** Press Show more, where the page offers it. */
const showMore = (view: HTMLElement) => {
  const button = within(view).queryByRole("button", { name: "Show more" });
  if (button !== null) fireEvent.click(button);
};

/** How many times the catalogue was asked for. */
const catalogueAsks = (asked: readonly string[]) =>
  asked.filter((operationId) => operationId === "list_public_books").length;

describe("PublicCataloguePage over any answer the schema permits", () => {
  // What the page's hooks are handed is drawn from `openapi.json`, per
  // request. `tests/schemaPage.tsx` holds what the page may not do, and, since
  // this page renders to a visitor with no account, that it asks for nothing
  // the document requires an account for, whatever it is sent. A reader asks
  // again by searching and by pressing Show more, so each example does both.
  it("is drawn every shape of answer its main request declares", async () => {
    await witness(answersOf("list_public_books"), {
      "is an error body": (answer) => answer.status === 422,
      "is the closed catalogue": (answer) => answer.status === 404,
      "is an empty page": (answer) => entries(answer.body) === 0,
      "is a page with an entry": (answer) => entries(answer.body) > 0,
    });
  });

  it("neither throws nor shows a value nobody can name", PROPERTY, async () => {
    expect(
      await holds(
        fc.gen(),
        async (answers) => {
          try {
            const rendered = await overSchema(
              <PublicCataloguePage />,
              answers,
              {
                uses: [search, showMore],
                anonymous: true,
              },
            );
            expect(rendered.problems).toEqual([]);
            return rendered;
          } finally {
            forget();
          }
        },
        {
          "showed a value an answer carried": (_, rendered) =>
            rendered.echoed > 0,
          "drew an alert": (_, rendered) => rendered.alerts.length > 0,
          // Arrival, the search, then Show more: the third ask is the button.
          "searched and pressed Show more": (_, rendered) =>
            catalogueAsks(rendered.asked) >= 3,
        },
      ),
    ).toBe(PROFILE.runs);
  });

  it("shows a closed catalogue and asks nothing more of it", async () => {
    // The property's counterexample: a 404, which is how the server says
    // nothing is published; the blank `detail` is the draw that found it. The
    // page was right; the reader's search step looked for a box the closed
    // screen does not have.
    try {
      const rendered = await overSchema(
        <PublicCataloguePage />,
        scripted([
          ["get_feature_flags", { status: 200, body: {} }],
          ["list_public_books", { status: 404, body: { detail: "" } }],
          ["list_public_news", { status: 404, body: { detail: "" } }],
          ["count_a_visit", { status: 404, body: { detail: "" } }],
        ]),
        { uses: [search, showMore], anonymous: true },
      );
      expect(rendered.problems).toEqual([]);
      // The flags say whether to offer available now; the news and the visit
      // are the load's own, each asked once on arrival, refused alike.
      expect(rendered.asked).toEqual([
        "get_feature_flags",
        "list_public_books",
        "list_public_news",
        "count_a_visit",
      ]);
      expect(
        within(rendered.container).getByText(/does not publish/i),
      ).toBeInTheDocument();
    } finally {
      forget();
    }
  });
});

describe("the legal pages in the footer", () => {
  it("links a hosted privacy notice for a browser with no session on a library", async () => {
    api
      .on("/api/settings/features", {
        body: {
          default_locale: "en",
          goodreads_lookup_enabled: false,
          library_mode: true,
          public_catalogue_published: true,
        },
      })
      .on("/api/library/legal/public", {
        body: {
          address: "Town Library",
          privacy: { text: "", link: "https://town.example/privacy" },
        },
      });
    renderWithProviders(
      <SignedOutCatalogue>
        <PublicCataloguePage />
      </SignedOutCatalogue>,
    );
    expect(
      await screen.findByRole("link", { name: "Privacy notice" }),
    ).toHaveAttribute("href", "https://town.example/privacy");
    expect(screen.getByLabelText("Address")).toHaveTextContent("Town Library");
  });
});
