/** Tests for src/app/components/NavBar.tsx: the top bar and its menu. */

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthMode } from "../../../src/api/generated/model";
import NavBar, {
  BAR_HEIGHT,
  BAR_OFFSET,
  BAR_STICKY,
} from "../../../src/app/components/NavBar";
import { makeUser, resetIds } from "../../factories";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

let api: MockApi;

beforeEach(() => {
  resetIds();
  api = mockApi();
  // Library mode polls the fetch inbox's counts for the Desk entry.
  api.on("/api/pickups/counts", {
    body: { to_fetch: 0, on_the_counter: 0, to_put_back: 0, to_fill: 0 },
  });
  URL.createObjectURL = vi.fn<typeof URL.createObjectURL>(
    () => "blob:mock-url",
  );
  URL.revokeObjectURL = vi.fn<(url: string) => void>();
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
});

type Props = React.ComponentProps<typeof NavBar>;

function renderNav(
  mode: AuthMode = AuthMode.local,
  onSignOut = vi.fn<Props["onSignOut"]>(),
  isSwitched = false,
) {
  renderWithProviders(
    <NavBar
      user={makeUser({ username: "kim" })}
      mode={mode}
      isSwitched={isSwitched}
      onSignOut={onSignOut}
    />,
  );
  return onSignOut;
}

/** The account menu, opened. */
async function openMenu() {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: /kim/ }));
  return { user, menu: within(screen.getByRole("menu")) };
}

describe("the bar's own height", () => {
  it("is the offset the content clears it by", () => {
    // Tailwind scans for whole class names, so these cannot be composed from
    // one number. This is what keeps them saying the same thing.
    expect(BAR_OFFSET).toBe(BAR_HEIGHT.replace("h-", "pt-"));
  });

  it("is where a sticky heading stops", () => {
    // The appearance picker's family headings stick under the bar. Composed
    // from the height they would generate no CSS, and a sticky heading with no
    // offset slides under the bar rather than stopping at it.
    expect(BAR_STICKY).toBe(BAR_HEIGHT.replace("h-", "top-"));
  });

  it("is applied to the bar", () => {
    renderNav();
    expect(screen.getByRole("navigation").className).toContain(BAR_HEIGHT);
  });
});

describe("the bar itself", () => {
  it("keeps the library, scanning and loans on the bar", () => {
    renderNav();
    const bar = within(screen.getByRole("navigation"));

    expect(bar.getByRole("link", { name: "Library" })).toHaveAttribute(
      "href",
      "/",
    );
    expect(bar.getByRole("link", { name: "Scan" })).toHaveAttribute(
      "href",
      "/scan",
    );
    expect(bar.getByRole("link", { name: "Loans" })).toHaveAttribute(
      "href",
      "/loans",
    );
  });

  it("names the scan page Scan, whatever glyph it wears", () => {
    // The icon is a magnifying glass because that screen is a lookup. The
    // label must not follow it to "Search", which is the library search box.
    renderNav();
    expect(
      screen.queryByRole("link", { name: "Search" }),
    ).not.toBeInTheDocument();
  });

  it("keeps everything else off the bar", () => {
    renderNav();
    const bar = screen.getByRole("navigation");
    for (const name of ["Stats", "Settings", "Trash"]) {
      expect(within(bar).queryByRole("link", { name })).not.toBeInTheDocument();
    }
  });

  it("marks the current section by more than colour", () => {
    // A bar marker under the active link, and aria-current with it, so the
    // current page is not a hue two people cannot tell apart.
    renderNav();
    const active = screen.getByRole("link", { name: "Library" });
    expect(active).toHaveAttribute("aria-current", "page");
    expect(active.className).toContain("after:");
  });

  it("shows who is signed in without opening anything", () => {
    renderNav();
    expect(screen.getByRole("button", { name: /kim/ })).toBeInTheDocument();
  });

  it("announces the trigger as a menu button", () => {
    renderNav();
    const trigger = screen.getByRole("button", { name: /kim/ });
    expect(trigger).toHaveAttribute("aria-haspopup", "menu");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
  });
});

describe("the menu", () => {
  it("stays closed until the trigger is used", () => {
    renderNav();
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("reports itself as expanded once open", async () => {
    renderNav();
    await openMenu();
    expect(screen.getByRole("button", { name: /kim/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("holds everything that left the bar", async () => {
    renderNav();
    const { menu } = await openMenu();

    for (const [name, href] of [
      ["Series", "/series"],
      ["Stats", "/stats"],
      ["Settings", "/settings"],
      ["Possible duplicates", "/duplicates"],
      ["Trash", "/trash"],
    ] as const) {
      expect(menu.getByRole("menuitem", { name })).toHaveAttribute(
        "href",
        href,
      );
    }
  });

  it("offers the patron register to an admin", async () => {
    renderWithProviders(
      <NavBar
        user={makeUser({ username: "kim", is_admin: true })}
        mode={AuthMode.local}
        isSwitched={false}
        onSignOut={vi.fn<Props["onSignOut"]>()}
      />,
    );
    const { menu } = await openMenu();
    expect(menu.getByRole("menuitem", { name: "Patrons" })).toHaveAttribute(
      "href",
      "/patrons",
    );
  });

  it("offers no patron register to a member", async () => {
    renderNav();
    const { menu } = await openMenu();
    expect(menu.queryByRole("menuitem", { name: "Patrons" })).toBeNull();
  });

  it("offers the patron search to a member in library mode", async () => {
    api.on("/api/settings/features", {
      body: {
        google_books_ready: false,
        goodreads_lookup_enabled: false,
        default_locale: "en",
        library_mode: true,
      },
    });
    renderNav();
    const { menu } = await openMenu();
    expect(
      await menu.findByRole("menuitem", { name: "Patrons" }),
    ).toHaveAttribute("href", "/patrons");
  });

  it("offers an admin no library statistics outside library mode", async () => {
    renderWithProviders(
      <NavBar
        user={makeUser({ username: "kim", is_admin: true })}
        mode={AuthMode.local}
        isSwitched={false}
        onSignOut={vi.fn<Props["onSignOut"]>()}
      />,
    );
    const { menu } = await openMenu();
    expect(
      menu.queryByRole("menuitem", { name: "Library Statistics" }),
    ).toBeNull();
  });

  it("offers the library statistics to a member in library mode", async () => {
    api.on("/api/settings/features", {
      body: {
        google_books_ready: false,
        goodreads_lookup_enabled: false,
        default_locale: "en",
        library_mode: true,
      },
    });
    renderNav();
    const { menu } = await openMenu();
    expect(
      await menu.findByRole("menuitem", { name: "Library Statistics" }),
    ).toHaveAttribute("href", "/statistics");
  });

  it("keeps the wishlist as a filtered library view", async () => {
    renderNav();
    const { menu } = await openMenu();
    expect(menu.getByRole("menuitem", { name: "Wishlist" })).toHaveAttribute(
      "href",
      "/?status=want_to_read&ownership=not_owned",
    );
  });

  it("closes after a destination is chosen", async () => {
    renderNav();
    const { user, menu } = await openMenu();

    await user.click(menu.getByRole("menuitem", { name: "Trash" }));

    await waitFor(() =>
      expect(screen.queryByRole("menu")).not.toBeInTheDocument(),
    );
  });

  it("closes when a click lands outside it", async () => {
    renderNav();
    const { user } = await openMenu();

    await user.click(document.body);

    await waitFor(() =>
      expect(screen.queryByRole("menu")).not.toBeInTheDocument(),
    );
  });

  it("closes on Escape and hands focus back to the trigger", async () => {
    // Without this the only way out by keyboard is to tab through every item.
    renderNav();
    const { user } = await openMenu();

    await user.keyboard("{Escape}");

    await waitFor(() =>
      expect(screen.queryByRole("menu")).not.toBeInTheDocument(),
    );
    expect(screen.getByRole("button", { name: /kim/ })).toHaveFocus();
  });

  it("stays open on any key but Escape", async () => {
    renderNav();
    const { user } = await openMenu();

    await user.keyboard("a");

    expect(screen.getByRole("menu")).toBeInTheDocument();
  });
});

describe("the account entries", () => {
  it("signs out through its callback", async () => {
    const onSignOut = renderNav();
    const { user, menu } = await openMenu();

    await user.click(menu.getByRole("menuitem", { name: "Logout" }));

    expect(onSignOut).toHaveBeenCalled();
  });

  it("closes the menu as it signs out", async () => {
    renderNav();
    const { user, menu } = await openMenu();

    await user.click(menu.getByRole("menuitem", { name: "Logout" }));

    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("switches account without ending the current session", async () => {
    // Deliberately keeps the session until a new login succeeds.
    const onSignOut = renderNav();
    const { menu } = await openMenu();

    expect(
      menu.getByRole("menuitem", { name: "Switch Account" }),
    ).toHaveAttribute("href", "/login");
    expect(onSignOut).not.toHaveBeenCalled();
  });

  describe("under proxy auth", () => {
    it("offers no sign out", async () => {
      // The upstream owns the session. Signing out here would clear local
      // state and the app would re-identify the same person immediately.
      renderNav(AuthMode.proxy);
      const { menu } = await openMenu();
      expect(
        menu.queryByRole("menuitem", { name: "Logout" }),
      ).not.toBeInTheDocument();
    });

    it("offers no switch account", async () => {
      renderNav(AuthMode.proxy);
      const { menu } = await openMenu();
      expect(
        menu.queryByRole("menuitem", { name: "Switch Account" }),
      ).not.toBeInTheDocument();
    });

    it("still offers everything that is not about the session", async () => {
      renderNav(AuthMode.proxy);
      const { menu } = await openMenu();
      expect(menu.getByRole("menuitem", { name: "Settings" })).toBeVisible();
      expect(
        menu.getByRole("menuitem", { name: /Export Library/ }),
      ).toBeVisible();
    });

    it("still says who is signed in", async () => {
      renderNav(AuthMode.proxy);
      expect(screen.getByRole("button", { name: /kim/ })).toBeInTheDocument();
    });

    it("offers no way back when there is nothing to come back from", async () => {
      renderNav(AuthMode.proxy);
      const { menu } = await openMenu();
      expect(
        menu.queryByRole("menuitem", { name: "Return to my account" }),
      ).not.toBeInTheDocument();
    });
  });

  describe("switched into a test account", () => {
    it("offers the way back", async () => {
      // A test account is not an admin, so the Settings section that started
      // the switch is not there to end it, and this mode offers nothing else.
      // Without this the admin is somebody else with no control on screen.
      renderNav(AuthMode.proxy, vi.fn(), true);
      const { menu } = await openMenu();
      expect(
        menu.getByRole("menuitem", { name: "Return to my account" }),
      ).toBeVisible();
    });

    it("hands the session back when it is chosen", async () => {
      const onSignOut = renderNav(AuthMode.proxy, vi.fn(), true);
      const { user, menu } = await openMenu();

      await user.click(
        menu.getByRole("menuitem", { name: "Return to my account" }),
      );

      expect(onSignOut).toHaveBeenCalled();
    });

    it("does not call it a logout", async () => {
      // Nothing here signs anybody out: it drops the switch token, and the
      // upstream names the admin again on the next request.
      renderNav(AuthMode.proxy, vi.fn(), true);
      const { menu } = await openMenu();
      expect(
        menu.queryByRole("menuitem", { name: "Logout" }),
      ).not.toBeInTheDocument();
    });
  });
});

describe("export", () => {
  /** The feature flags endpoint, which the bar reads to decide the formats. */
  function stubFlags(libraryMode: boolean) {
    api.on("/api/settings/features", {
      body: {
        google_books_ready: false,
        goodreads_lookup_enabled: false,
        default_locale: "en",
        library_mode: libraryMode,
      },
    });
  }

  it("reveals the format picker", async () => {
    renderNav();
    const { user, menu } = await openMenu();
    await user.click(menu.getByRole("menuitem", { name: /Export Library/ }));

    expect(screen.getByRole("button", { name: "csv" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "txt" })).toBeInTheDocument();
  });

  it("folds the format picker away when the menu closes", async () => {
    renderNav();
    const { user, menu } = await openMenu();
    await user.click(menu.getByRole("menuitem", { name: /Export Library/ }));
    await user.keyboard("{Escape}");

    await openMenu();

    expect(
      screen.queryByRole("button", { name: "csv" }),
    ).not.toBeInTheDocument();
  });

  it("exports in the chosen format", async () => {
    api.on("/api/books/export", {
      body: "txt",
      headers: { "content-type": "text/plain" },
    });
    renderNav();

    const { user, menu } = await openMenu();
    await user.click(menu.getByRole("menuitem", { name: /Export Library/ }));
    await user.click(screen.getByRole("button", { name: "txt" }));

    await waitFor(() =>
      expect(api.lastCall("/api/books/export")?.url).toContain("format=txt"),
    );
  });

  it("does not offer MARCXML to a household", async () => {
    // An exchange format for handing a catalogue to another institution. The
    // server refuses it without library mode, so this is about not putting a
    // format nobody here can use in front of everybody.
    stubFlags(false);
    renderNav();

    const { user, menu } = await openMenu();
    await user.click(menu.getByRole("menuitem", { name: /Export Library/ }));

    expect(screen.getByRole("button", { name: "csv" })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "marcxml" }),
    ).not.toBeInTheDocument();
  });

  it("offers the offline page to a household, and says what it is", async () => {
    stubFlags(false);
    renderNav();

    const { user, menu } = await openMenu();
    await user.click(menu.getByRole("menuitem", { name: /Export Library/ }));

    expect(screen.getByRole("button", { name: "html" })).toHaveAttribute(
      "title",
      "A web page that opens without a connection",
    );
  });

  it("offers MARCXML in library mode", async () => {
    stubFlags(true);
    renderNav();

    const { user, menu } = await openMenu();
    await user.click(menu.getByRole("menuitem", { name: /Export Library/ }));

    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "marcxml" }),
      ).toBeInTheDocument(),
    );
  });

  it("says so when the server refuses", async () => {
    // **The blocking half of the rate limit change.** The bar read only the
    // trigger from a hook that also returns the error, and the click closed
    // the menu, so a refused export was a button that silently stopped
    // working. A 429 added on top of that ships a regression rather than a
    // feature.
    api.on("/api/books/export", {
      status: 429,
      body: { detail: "Too many attempts. Please wait and try again." },
    });
    renderNav();

    const { user, menu } = await openMenu();
    await user.click(menu.getByRole("menuitem", { name: /Export Library/ }));
    await user.click(screen.getByRole("button", { name: "csv" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Too many attempts",
    );
  });

  it("keeps a refusal folded away with the picker", async () => {
    api.on("/api/books/export", {
      status: 429,
      body: { detail: "Too many attempts. Please wait and try again." },
    });
    renderNav();
    const { user, menu } = await openMenu();
    await user.click(menu.getByRole("menuitem", { name: /Export Library/ }));
    await user.click(screen.getByRole("button", { name: "csv" }));
    await screen.findByRole("alert");
    await user.keyboard("{Escape}");

    await openMenu();

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("keeps the format panel open so a refusal has somewhere to appear", async () => {
    // **Driven on the success path deliberately.** Asserting it beside a
    // refusal would wait for the alert first, and would then redden whenever
    // the alert did, which is the arm above twice rather than a claim of its
    // own. The claim here is only that the click does not unmount the place a
    // message would go.
    //
    // **Asserted on the format panel, not on the dropdown.** The `menu` role
    // is on the outer popover, which `menuOpen` gates; the error region and
    // these buttons are gated by `exportOpen`. Closing the second alone
    // unmounts the place a message goes and leaves the `menu` in the
    // document, so an assertion on the role was green over the defect this
    // arm is named for.
    api.on("/api/books/export", {
      body: "Title,Author",
      headers: { "content-type": "text/csv" },
    });
    renderNav();

    const { user, menu } = await openMenu();
    await user.click(menu.getByRole("menuitem", { name: /Export Library/ }));
    await user.click(screen.getByRole("button", { name: "csv" }));

    await waitFor(() =>
      expect(api.lastCall("/api/books/export")).toBeDefined(),
    );
    expect(screen.getByRole("button", { name: "csv" })).toBeInTheDocument();
  });

  it("marks the format buttons busy while one is running", async () => {
    // The hook's other unread value. Without it a slow export looks like a
    // click that did nothing, which is the same complaint one refusal deeper.
    let release: (() => void) | undefined;
    api.on("/api/books/export", async () => {
      await new Promise<void>((resolve) => {
        release = resolve;
      });
      return { body: "Title,Author", headers: { "content-type": "text/csv" } };
    });
    renderNav();

    const { user, menu } = await openMenu();
    await user.click(menu.getByRole("menuitem", { name: /Export Library/ }));
    await user.click(screen.getByRole("button", { name: "csv" }));

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "csv" })).toBeDisabled(),
    );
    release?.();
  });

  it("exports MARCXML when it is chosen", async () => {
    stubFlags(true);
    api.on("/api/books/export", {
      body: "<collection/>",
      headers: { "content-type": "application/marcxml+xml" },
    });
    renderNav();

    const { user, menu } = await openMenu();
    await user.click(menu.getByRole("menuitem", { name: /Export Library/ }));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "marcxml" }),
      ).toBeInTheDocument(),
    );
    await user.click(screen.getByRole("button", { name: "marcxml" }));

    await waitFor(() =>
      expect(api.lastCall("/api/books/export")?.url).toContain(
        "format=marcxml",
      ),
    );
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

describe("the Desk entry's count", () => {
  it("says how many copies wait to be fetched or put back, and titles to fill, in library mode", async () => {
    stubLibraryMode(true);
    api.on("/api/pickups/counts", {
      body: { to_fetch: 2, on_the_counter: 4, to_put_back: 1, to_fill: 2 },
    });
    renderNav();
    const { menu } = await openMenu();

    expect(
      await menu.findByRole("menuitem", { name: /Desk.*5 waiting/ }),
    ).toHaveAttribute("href", "/desk");
  });

  it("says nothing beside the Desk entry when nothing waits", async () => {
    stubLibraryMode(true);
    renderNav();
    const { menu } = await openMenu();
    await waitFor(() =>
      expect(
        api.calls.some((call) => call.url.includes("/api/pickups/counts")),
      ).toBe(true),
    );

    expect(menu.getByRole("menuitem", { name: "Desk" })).toBeInTheDocument();
  });

  it("asks a household for no count", async () => {
    stubLibraryMode(false);
    renderNav();
    const { menu } = await openMenu();
    await menu.findByRole("menuitem", { name: "Desk" });

    expect(
      api.calls.some((call) => call.url.includes("/api/pickups/counts")),
    ).toBe(false);
  });
});
