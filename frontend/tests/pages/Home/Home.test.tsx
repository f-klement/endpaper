/** Tests for src/pages/Home/Home.tsx: composition and states. */

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import fc from "fast-check";
import { beforeEach, describe, expect, it } from "vitest";

import { en } from "../../../src/i18n/en";
import Home from "../../../src/pages/Home";
import {
  AVAILABLE_COLUMNS,
  libraryColumnsPreference,
} from "../../../src/lib/libraryColumns";
import { libraryViewPreference } from "../../../src/lib/libraryView";
import {
  makeBook,
  makeBookPage,
  makeCollection,
  makeTagSet,
  resetIds,
} from "../../factories";
import { answersOf } from "../../lib/schemaArbitrary";
import { holds, PROFILE, PROPERTY, witness } from "../../property";
import { forget, overSchema } from "../../schemaPage";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

let api: MockApi;

beforeEach(() => {
  resetIds();
  api = mockApi();
  api.on("/api/books/tags", { body: makeTagSet() });
});

describe("Home", () => {
  it("shows skeletons while the first page loads", () => {
    api.on(/\/api\/books\?/, { body: makeBookPage([]) });
    renderWithProviders(<Home isAdmin />);
    expect(screen.getByTestId("book-skeletons")).toBeInTheDocument();
  });

  it("renders the books it receives", async () => {
    api.on(/\/api\/books\?/, {
      body: makeBookPage([
        makeBook({ title: "Dune" }),
        makeBook({ title: "Neuromancer" }),
      ]),
    });
    renderWithProviders(<Home isAdmin />);

    expect(await screen.findByText("Dune")).toBeInTheDocument();
    expect(screen.getByText("Neuromancer")).toBeInTheDocument();
  });

  it("shows the total alongside the heading", async () => {
    api.on(/\/api\/books\?/, {
      body: makeBookPage([makeBook()], { total: 137 }),
    });
    renderWithProviders(<Home isAdmin />);
    expect(await screen.findByText("137")).toBeInTheDocument();
  });

  it("prompts a first-time member to scan something", async () => {
    api.on(/\/api\/books\?/, { body: makeBookPage([]) });
    renderWithProviders(<Home isAdmin />);

    expect(await screen.findByText("No books found")).toBeInTheDocument();
    expect(
      screen.getByText("Scan a barcode to add your first book"),
    ).toBeInTheDocument();
  });

  it("suggests loosening filters when a filtered search is empty", async () => {
    api.on(/\/api\/books\?/, { body: makeBookPage([]) });
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("No books found");

    await userEvent.setup().click(screen.getByRole("button", { name: "Read" }));

    expect(
      await screen.findByText("Try adjusting your filters"),
    ).toBeInTheDocument();
  });

  it("reports a load failure with a retry", async () => {
    api.on(/\/api\/books\?/, {
      status: 500,
      body: { detail: "Server exploded" },
    });
    renderWithProviders(<Home isAdmin />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Server exploded",
    );
    expect(
      screen.getByRole("button", { name: "Try again" }),
    ).toBeInTheDocument();
  });

  it("links to the scan page", async () => {
    api.on(/\/api\/books\?/, { body: makeBookPage([]) });
    renderWithProviders(<Home isAdmin />);
    expect(await screen.findByRole("link", { name: "+ Scan" })).toHaveAttribute(
      "href",
      "/scan",
    );
  });

  it("opens the tag panel on demand", async () => {
    api.on(/\/api\/books\?/, { body: makeBookPage([]) });
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("No books found");

    // Collapsed to begin with, so the grid is not pushed off screen.
    expect(
      screen.queryByRole("button", { name: "Fantasy" }),
    ).not.toBeInTheDocument();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Tags/ }));

    // Two steps now: the panel, then the category. The curated vocabulary is
    // 105 tags, so the categories inside the panel start closed too.
    await user.click(await screen.findByRole("button", { name: /Genre/ }));

    expect(
      await screen.findByRole("button", { name: "Fantasy" }),
    ).toBeInTheDocument();
  });

  it("offers Load more only while pages remain", async () => {
    api.on(/\/api\/books\?/, {
      body: makeBookPage([makeBook()], { total: 5 }),
    });
    renderWithProviders(<Home isAdmin />);
    expect(
      await screen.findByRole("button", { name: "Load more" }),
    ).toBeInTheDocument();
  });

  it("hides Load more once everything is shown", async () => {
    api.on(/\/api\/books\?/, {
      body: makeBookPage([makeBook()], { total: 1 }),
    });
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Dune");
    expect(
      screen.queryByRole("button", { name: "Load more" }),
    ).not.toBeInTheDocument();
  });

  it("appends the next page when Load more is clicked", async () => {
    let page = 0;
    api.on(/\/api\/books\?/, (url) => {
      // Home also asks how many books are unconfirmed, and that request hits
      // the same path. Counting it here would hand the grid page 3 while the
      // test waited for page 2.
      if (url.includes("ownership=unknown")) {
        return { body: makeBookPage([], { total: 0 }) };
      }
      page += 1;
      return {
        body: makeBookPage([makeBook({ title: `Book ${page}` })], {
          total: 2,
          page,
        }),
      };
    });
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Book 1");

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Load more" }));

    await waitFor(() => expect(screen.getByText("Book 2")).toBeInTheDocument());
    // The first page is still on screen: appended, not replaced.
    expect(screen.getByText("Book 1")).toBeInTheDocument();
  });
});

describe("Home's view toggle", () => {
  beforeEach(() => {
    localStorage.clear();
    api.on(/\/api\/books\?/, {
      body: makeBookPage([makeBook({ title: "Dune", publisher: "Chilton" })]),
    });
  });

  it("starts on the covers", async () => {
    renderWithProviders(<Home isAdmin />);

    expect(await screen.findByText("Dune")).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("switches the grid for a table", async () => {
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Dune");

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Table" }));

    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("Chilton")).toBeInTheDocument();
  });

  it("remembers the choice in this browser", async () => {
    // Local first, like the saved views: a habit rather than library data,
    // and it needs no endpoint and no migration to be useful.
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Dune");

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Table" }));

    expect(localStorage.getItem("libraryView")).toBe("table");
  });

  it("switches the grid for dense rows", async () => {
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Dune");

    await userEvent.setup().click(screen.getByRole("button", { name: "List" }));

    expect(screen.getByRole("list")).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    expect(localStorage.getItem("libraryView")).toBe("list");
  });

  it("shows the covers again while selecting", async () => {
    // The checkbox lives on a card, so a selection offered from a table would
    // be a selection that does nothing.
    localStorage.setItem("libraryView", "table");
    renderWithProviders(<Home isAdmin />);
    await screen.findByRole("table");

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Select" }));

    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows the covers again while selecting from the list", async () => {
    // The same rule, and the reason the selection is tested before the view
    // rather than beside it: a third view must not reintroduce a selection
    // with nothing to tick.
    localStorage.setItem("libraryView", "list");
    renderWithProviders(<Home isAdmin />);
    await screen.findByRole("list");

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Select" }));

    expect(screen.getAllByRole("checkbox").length).toBeGreaterThan(0);
  });
});

describe("Home as the wishlist", () => {
  // The wishlist is a saved view rather than a page, and it used to look like
  // one: headed "Library", and telling a reader whose wishlist was empty to go
  // and scan a barcode, which is the opposite of what an empty wishlist means.
  const WISHLIST = "/?status=want_to_read&ownership=not_owned";

  it("is headed as the wishlist, not the library", async () => {
    api.on(/\/api\/books\?/, { body: makeBookPage([makeBook()]) });
    renderWithProviders(<Home isAdmin />, { route: WISHLIST });

    expect(await screen.findByText("Wishlist")).toBeInTheDocument();
  });

  it("says nothing is missing rather than nothing is here", async () => {
    api.on(/\/api\/books\?/, { body: makeBookPage([]) });
    renderWithProviders(<Home isAdmin />, { route: WISHLIST });

    expect(
      await screen.findByText("Nothing on the wishlist"),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Scan a barcode to add your first book"),
    ).not.toBeInTheDocument();
  });

  it("says how a book reaches the wishlist, not to adjust the filters", async () => {
    // The view is two filters, so the library's own empty hint would tell a
    // reader to loosen the very filters that make it the wishlist.
    api.on(/\/api\/books\?/, { body: makeBookPage([]) });
    renderWithProviders(<Home isAdmin />, { route: WISHLIST });

    expect(
      await screen.findByText(
        "A book you want but do not own yet: mark it as want to read and not owned.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Try adjusting your filters"),
    ).not.toBeInTheDocument();
  });

  it("stays the wishlist when a search is typed into it", async () => {
    // Only the two fields that define the view are compared, so narrowing it
    // does not throw you back to the library.
    api.on(/\/api\/books\?/, { body: makeBookPage([makeBook()]) });
    renderWithProviders(<Home isAdmin />, { route: `${WISHLIST}&query=dune` });

    expect(await screen.findByText("Wishlist")).toBeInTheDocument();
  });
});

describe("Home selection mode", () => {
  beforeEach(() => {
    api.on(/\/api\/books\?/, (url) =>
      url.includes("ownership=unknown")
        ? { body: makeBookPage([], { total: 0 }) }
        : {
            body: makeBookPage([
              makeBook({ title: "Dune" }),
              makeBook({ title: "Neuromancer" }),
            ]),
          },
    );
  });

  it.each([
    ["a member", false, ["Novels"]],
    ["an admin", true, ["Local history", "Novels", "Rare", "Reference"]],
  ])(
    "offers %s's selection only the collections they may file into",
    async (_reader, isAdmin, offered) => {
      api.on("/api/collections", {
        body: [
          makeCollection({ name: "Novels" }),
          makeCollection({ name: "Reference", access: "reserved" }),
          makeCollection({ name: "Rare", access: "approval" }),
          makeCollection({ name: "Local history", access: "reading_room" }),
        ],
      });
      renderWithProviders(<Home isAdmin={isAdmin} />);
      await screen.findByText("Dune");
      const user = userEvent.setup();
      await user.click(screen.getByRole("button", { name: "Select" }));
      // The collection picker sits behind the bar's disclosure.
      await user.click(screen.getByRole("button", { name: en["bulk.more"] }));

      const picker = await screen.findByRole("combobox", {
        name: "Put in a collection",
      });
      const names = within(picker)
        .getAllByRole("option")
        .map((option) => option.textContent);
      expect(names).toEqual([
        "Put in a collection",
        ...offered,
        en["bulk.clearCollection"],
      ]);
    },
  );

  it("is off to begin with, so a tap opens the book", async () => {
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Dune");
    expect(screen.queryByText(/selected/)).not.toBeInTheDocument();
  });

  it("starts when asked", async () => {
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Dune");

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Select" }));

    expect(screen.getByText("0 selected")).toBeInTheDocument();
  });

  it("counts what has been ticked", async () => {
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Dune");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Select" }));

    await user.click(screen.getByRole("checkbox", { name: "Dune" }));

    expect(screen.getByText("1 selected")).toBeInTheDocument();
  });

  it("selects only the books actually loaded", async () => {
    // "Select all" cannot honestly mean rows the reader has not paged in.
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Dune");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Select" }));

    await user.click(screen.getByRole("button", { name: "Select all" }));

    expect(screen.getByText("2 selected")).toBeInTheDocument();
  });

  it("marks the selection as being on the shelf", async () => {
    api.on("/api/books/bulk", {
      body: { updated: 2, unchanged: 0, skipped: 0 },
    });
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Dune");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Select" }));
    await user.click(screen.getByRole("button", { name: "Select all" }));

    await user.click(
      screen.getByRole("button", { name: "Mark as on the shelf" }),
    );

    await waitFor(() =>
      expect(api.lastCall("/books/bulk", "POST")?.body).toMatchObject({
        action: "set_ownership",
        value: "owned",
      }),
    );
  });

  it("ends when done, and the cards become links again", async () => {
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Dune");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Select" }));

    await user.click(screen.getByRole("button", { name: "Done" }));

    expect(screen.queryByText(/selected/)).not.toBeInTheDocument();
    expect(screen.getAllByRole("link").length).toBeGreaterThan(0);
  });

  it("opens the print dialog for the ticked books, and closes it", async () => {
    api
      .on("/api/labels/stocks", { body: [] })
      .on("/api/settings/classification-schemes", { body: [] });
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Dune");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Select" }));
    await user.click(screen.getByRole("checkbox", { name: "Dune" }));
    await user.click(screen.getByRole("button", { name: /More actions/ }));

    await user.click(screen.getByRole("button", { name: "Print labels" }));

    const dialog = screen.getByRole("dialog", { name: "Print labels" });
    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("offers no way in when the shelf is empty", async () => {
    api.on(/\/api\/books\?/, { body: makeBookPage([]) });
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("No books found");
    expect(
      screen.queryByRole("button", { name: "Select" }),
    ).not.toBeInTheDocument();
  });
});

describe("Home unconfirmed banner", () => {
  function stubCounts(unconfirmed: number) {
    api.on(/\/api\/books\?/, (url) =>
      url.includes("ownership=unknown")
        ? { body: makeBookPage([], { total: unconfirmed }) }
        : { body: makeBookPage([makeBook({ title: "Dune" })]) },
    );
  }

  it("appears when books are waiting to be confirmed", async () => {
    stubCounts(9);
    renderWithProviders(<Home isAdmin />);
    expect(
      await screen.findByText(/9 books have not been confirmed/),
    ).toBeInTheDocument();
  });

  it("stays away when there are none", async () => {
    stubCounts(0);
    renderWithProviders(<Home isAdmin />);
    await screen.findByText("Dune");
    expect(
      screen.queryByText(/have not been confirmed/),
    ).not.toBeInTheDocument();
  });

  it("filters to them and starts selecting in one step", async () => {
    stubCounts(9);
    renderWithProviders(<Home isAdmin />);
    await screen.findByText(/9 books have not been confirmed/);

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Review them" }));

    expect(screen.getByText("0 selected")).toBeInTheDocument();
    await waitFor(() =>
      expect(api.lastCall(/ownership=unknown&/)).toBeDefined(),
    );
  });

  it("steps aside while selecting, since the nudge is already being acted on", async () => {
    stubCounts(9);
    renderWithProviders(<Home isAdmin />);
    await screen.findByText(/9 books have not been confirmed/);

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Review them" }));

    expect(
      screen.queryByText(/have not been confirmed/),
    ).not.toBeInTheDocument();
  });
});

/** The entries of a page body, or `undefined` for one that is not a page. */
const items = (body: unknown) =>
  (body as { items?: unknown[] } | undefined)?.items;

describe("Home over any answer the schema permits", () => {
  // What the page's hooks are handed is drawn from `openapi.json`, per
  // request, so an error body, an empty page, a field at its bound and a null
  // where one is allowed each reach the page as a server could send them.
  // The view is drawn too, since each of the three draws the books its own
  // way, and so is a table of every column it offers, which is where most of
  // a book's fields reach the page. `tests/schemaPage.tsx` holds what the
  // page may not do.
  const DRAWS = fc.record({
    view: fc.constantFrom("grid", "table", "list"),
    everyColumn: fc.boolean(),
    answers: fc.gen(),
  });

  it("is drawn an error body, an empty page and a page of books", async () => {
    await witness(answersOf("list_books"), {
      "is an error body": (answer) => answer.status === 422,
      "is an empty page": (answer) =>
        answer.status === 200 && items(answer.body)?.length === 0,
      "is a page of books": (answer) =>
        answer.status === 200 && (items(answer.body)?.length ?? 0) > 0,
    });
  });

  it("neither throws nor shows a value nobody can name", PROPERTY, async () => {
    expect(
      await holds(
        DRAWS,
        async ({ view, everyColumn, answers }) => {
          for (const mode of ["household", "cataloguer"] as const) {
            localStorage.setItem(libraryViewPreference.keyFor(mode), view);
            if (everyColumn) {
              localStorage.setItem(
                libraryColumnsPreference.keyFor(mode),
                AVAILABLE_COLUMNS[mode].join(","),
              );
            }
          }
          try {
            const rendered = await overSchema(<Home isAdmin />, answers);
            expect(rendered.problems).toEqual([]);
            return {
              books:
                rendered.container.querySelectorAll('a[href^="/book/"]').length,
              alerts: rendered.alerts.length,
            };
          } finally {
            forget();
          }
        },
        {
          "drew a book onto the page": (_, rendered) => rendered.books > 0,
          "drew an alert": (_, rendered) => rendered.alerts > 0,
        },
      ),
    ).toBe(PROFILE.runs);
  });
});
