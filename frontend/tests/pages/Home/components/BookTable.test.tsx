/** Tests for src/pages/Home/components/BookTable.tsx. */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  BookCondition,
  BookFormat,
  BookSort,
  ClassificationScheme,
  HeadingKind,
  LendingWillingness,
  ReadStatus,
  RecordOrigin,
} from "../../../../src/api/generated/model";
import BookTable from "../../../../src/pages/Home/components/BookTable";
import {
  AVAILABLE_COLUMNS,
  DEFAULT_COLUMNS,
} from "../../../../src/lib/libraryColumns";
import { makeBook, makeTag, makeUser, resetIds } from "../../../factories";
import { renderLocalised } from "../../../utils";

beforeEach(resetIds);

const DUNE = () =>
  makeBook({
    title: "Dune",
    author: "Frank Herbert",
    publisher: "Chilton",
    year: 1965,
    page_count: 412,
    language: "en",
    location: "Loft box 3",
    format: BookFormat.paperback,
    condition: BookCondition.good,
    my_status: ReadStatus.reading,
    my_rating: 4,
    series_name: "Dune",
    series_index: 1,
    added_by: makeUser({ username: "kim" }),
    tags: [makeTag({ name: "Science Fiction" })],
    purchase_price_minor: 1299,
    purchase_currency: "EUR",
    purchase_source: "The Oxfam on the high street",
    lending: LendingWillingness.happy,
    discuss_with: [makeUser({ username: "ana" })],
  });

type TableProps = Parameters<typeof BookTable>[0];

function renderTable(props: Partial<TableProps> = {}) {
  return renderLocalised(
    <BookTable
      books={[DUNE()]}
      columns={DEFAULT_COLUMNS.household}
      sort={BookSort.title_asc}
      onSortChange={() => {}}
      isLoading={false}
      hasMore={false}
      isLoadingMore={false}
      onLoadMore={() => {}}
      {...props}
    />,
  );
}

describe("BookTable", () => {
  it("shows the metadata a grid of covers cannot", () => {
    renderTable();

    const row = screen.getAllByRole("row")[1]!;
    for (const value of [
      "Frank Herbert",
      "Chilton",
      "1965",
      "412",
      "Loft box 3",
      "Paperback",
      "Good",
      "Science Fiction",
      "kim",
      "12.99 EUR",
      "The Oxfam on the high street",
      "Happy to lend",
      // The names, not a tick: "ask about it" is only useful if it says whom.
      "ana",
    ]) {
      expect(within(row).getByText(value)).toBeInTheDocument();
    }
  });

  it("heads every column with a whole phrase", () => {
    renderTable();

    expect(
      screen.getByRole("columnheader", { name: /Year published/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: /Page count/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: /Reading status/ }),
    ).toBeInTheDocument();
  });

  it("links only the title", () => {
    // A whole row of links is one destination announced once per column, and
    // a reader copying a publisher out of a cell should not navigate.
    renderTable();

    const row = screen.getAllByRole("row")[1]!;
    expect(within(row).getAllByRole("link")).toHaveLength(1);
    expect(within(row).getByRole("link")).toHaveTextContent("Dune");
  });

  it("says which column is ordering the list", () => {
    renderTable({ sort: BookSort.title_asc });

    expect(screen.getByRole("columnheader", { name: /Title/ })).toHaveAttribute(
      "aria-sort",
      "ascending",
    );
  });

  it("asks the server for the other direction", async () => {
    const onSortChange = vi.fn<TableProps["onSortChange"]>();
    renderTable({ sort: BookSort.title_asc, onSortChange });

    await userEvent
      .setup()
      .click(
        within(screen.getByRole("columnheader", { name: /Title/ })).getByRole(
          "button",
        ),
      );

    expect(onSortChange).toHaveBeenCalledWith(BookSort.title_desc);
  });

  it("marks a sortable column before it is the active one", () => {
    // Only six of them can be sorted. With the chevron shown only when
    // active, the only always-visible difference was a hover colour, so the
    // feature was there and nobody could find it.
    renderTable({ sort: BookSort.title_asc });

    const author = screen.getByRole("columnheader", { name: /Author/ });
    expect(author).toHaveAttribute("aria-sort", "none");
    expect(
      within(author).getByRole("button").querySelector("svg"),
    ).not.toBeNull();
  });

  it("does not offer to sort a column the server cannot order by", () => {
    // Sorting those in the browser would sort only the page that has been
    // loaded, silently.
    renderTable();

    const publisher = screen.getByRole("columnheader", { name: /Publisher/ });
    expect(within(publisher).queryByRole("button")).toBeNull();
    expect(publisher).not.toHaveAttribute("aria-sort");
  });

  it("leaves a cell empty rather than inventing a value", () => {
    renderTable({
      books: [makeBook({ title: "Bare", publisher: null, year: null })],
    });

    const row = screen.getAllByRole("row")[1]!;
    expect(within(row).getByRole("link")).toHaveTextContent("Bare");
  });

  it("dates Bought on to the day the copy was bought", () => {
    // **The rendered half of the purchase date reading a day early.**
    // `purchased_at` is the only `format: date` field the API publishes, a
    // bare `YYYY-MM-DD`, and `new Date` reads one as UTC midnight. Against the
    // zone pinned in `tests/setup.ts` this cell read `1/4/2026` for a copy
    // bought on the fifth, for every member west of Greenwich, and no arm in
    // the suite looked at this column.
    //
    // **Driven through the component rather than through `numericDate`,**
    // because the unit arm beside it in `tests/lib/date.test.ts` cannot see
    // the column being wired to the wrong renderer, which is the other way
    // this cell can be a day out.
    renderTable({ books: [{ ...DUNE(), purchased_at: "2026-01-05" }] });

    const headers = screen
      .getAllByRole("columnheader")
      .map((cell) => cell.textContent ?? "");
    const column = headers.findIndex((text) => text.includes("Bought on"));
    // The column has to be drawn for the assertion below to mean anything: a
    // missing header gives `-1`, which would read a cell from the end of the
    // row and could pass on the wrong one.
    expect(column).toBeGreaterThan(-1);

    const row = screen.getAllByRole("row")[1]!;
    expect(within(row).getAllByRole("cell")[column]).toHaveTextContent(
      "1/5/2026",
    );
  });

  it("scrolls inside its own container", () => {
    // The page body must never scroll sideways: it would take the navigation
    // and the header with it, which on a touch device loses the app.
    const { container } = renderTable();

    const table = container.querySelector("table");
    expect(table?.parentElement?.className).toContain("overflow-x-auto");
  });

  it("draws placeholders while the first page loads", () => {
    renderTable({ isLoading: true });

    expect(screen.getByTestId("book-table-skeletons")).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("draws only the columns it is handed", () => {
    renderTable({ columns: ["title", "author"] });

    expect(screen.getAllByRole("columnheader")).toHaveLength(2);
    expect(
      screen.queryByRole("columnheader", { name: /Publisher/ }),
    ).toBeNull();
  });

  it("draws them in the table's order whatever order they arrive in", () => {
    renderTable({ columns: ["publisher", "author", "title"] });

    expect(
      screen.getAllByRole("columnheader").map((cell) => cell.textContent),
    ).toEqual(["Title", "Author", "Publisher"]);
  });
});

/**
 * The two columns a cataloguer works from.
 *
 * Both read data that was already on the payload: `classifications`, which #19
 * shipped. Nothing here is derived and nothing new is stored, which is what
 * made this ticket an S.
 */
describe("BookTable, the cataloguer's columns", () => {
  const CATALOGUED = () =>
    makeBook({
      title: "Emotion and stress",
      author: "E. Ochsner",
      publisher: "Chilton",
      year: 2022,
      location: "Reading room, case 2",
      classifications: [
        { scheme: ClassificationScheme.ddc, number: "155.9042", label: null },
        {
          scheme: ClassificationScheme.lcc,
          number: "BF575.S75 E64 2022",
          label: null,
        },
        { scheme: ClassificationScheme.lcsh, number: "Stress management" },
        {
          scheme: ClassificationScheme.gnd,
          number: "4203576-4",
          label: "Stressbewältigung",
        },
      ],
    });

  function cell(name: RegExp): HTMLElement {
    const headers = screen.getAllByRole("columnheader");
    const index = headers.findIndex((header) => name.test(header.textContent!));
    expect(index).toBeGreaterThanOrEqual(0);
    return within(screen.getAllByRole("row")[1]!).getAllByRole("cell")[index]!;
  }

  it("names the scheme on every call number", () => {
    // `ClassificationPanel`'s reason, and it is the same one: `004` is
    // computing in Dewey and is not a Library of Congress call number at all.
    renderTable({
      books: [CATALOGUED()],
      columns: ["title", "callNumber"],
    });

    expect(cell(/Call number/)).toHaveTextContent(
      "Dewey 155.9042 · Library of Congress BF575.S75 E64 2022",
    );
  });

  it("leads the call number with its collection's prefix", () => {
    renderTable({
      books: [{ ...CATALOGUED(), call_number_prefix: "REF" }],
      columns: ["title", "callNumber"],
    });

    expect(cell(/Call number/)).toHaveTextContent(
      "REF Dewey 155.9042 · Library of Congress BF575.S75 E64 2022",
    );
  });

  it("shows a copy's own call number in place of its title's", () => {
    renderTable({
      books: [
        { ...CATALOGUED(), call_number_prefix: "REF", call_number: "030 BRI" },
      ],
      columns: ["title", "callNumber"],
    });

    expect(cell(/Call number/).textContent).toBe("REF 030 BRI");
  });

  it("keeps the subjects out of the call number", () => {
    // The split is `ClassificationScheme`'s own: GND is an authority file
    // rather than a shelf order, and an LCSH heading is a phrase.
    renderTable({
      books: [CATALOGUED()],
      columns: ["title", "callNumber", "classification"],
    });

    expect(cell(/Call number/)).not.toHaveTextContent("Stress management");
    expect(cell(/Subjects/)).toHaveTextContent(
      "Stress management, Stressbewältigung",
    );
    expect(cell(/Subjects/)).not.toHaveTextContent("155.9042");
  });

  it("names the catalogue a record came from", () => {
    renderTable({
      books: [makeBook({ title: "Solaris", record_origin: RecordOrigin.dnb })],
      columns: ["title", "origin"],
    });

    expect(cell(/Record source/)).toHaveTextContent("German National Library");
  });

  it("reads a record nobody recorded the origin of as unknown", () => {
    // Every row older than the column is null, and a blank cell would read as
    // a record with no source rather than one whose source was never asked.
    renderTable({
      books: [makeBook({ title: "Solaris", record_origin: null })],
      columns: ["title", "origin"],
    });

    expect(cell(/Record source/)).toHaveTextContent("Unknown");
  });

  it("keeps a carrier out of the column headed Subjects", () => {
    // `#162` on the one surface that asserts "subject" in words. A carrier is
    // the physical form of the thing, so listing `CD-ROM` under a header
    // reading Subjects is the defect stated in the table's own heading. It is
    // still shown on the book page and in the filter panel, marked.
    renderTable({
      books: [
        makeBook({
          title: "Emotion and stress",
          classifications: [
            {
              scheme: ClassificationScheme.gnd,
              number: "4203576-4",
              label: "Stressbewältigung",
            },
            {
              scheme: ClassificationScheme.gnd,
              number: "4139307-7",
              label: "CD-ROM",
              kind: HeadingKind.carrier,
            },
          ],
        }),
      ],
      columns: ["title", "classification"],
    });

    expect(cell(/Subjects/)).toHaveTextContent("Stressbewältigung");
    expect(cell(/Subjects/)).not.toHaveTextContent("CD-ROM");
  });

  it("shows the GND heading rather than its identifier", () => {
    // Its `number` is an opaque id and its `label` is the heading. LCSH is the
    // other way round, which is why the fallback goes label first.
    renderTable({
      books: [CATALOGUED()],
      columns: ["title", "classification"],
    });

    expect(cell(/Subjects/)).not.toHaveTextContent("4203576-4");
  });

  it("does not read the shelf note as a call number", () => {
    // The obvious shortcut and the mistake. `location` is prose about where a
    // book stands in this house; it sorts against nothing and means nothing
    // outside it.
    renderTable({
      books: [makeBook({ location: "Reading room, case 2" })],
      columns: ["title", "callNumber", "location"],
    });

    expect(cell(/Call number/).textContent).toBe("");
    expect(cell(/Where it is/)).toHaveTextContent("Reading room, case 2");
  });

  it("asks the server for a shelf order, not for the cell's text", async () => {
    // The cell reads "Dewey 155.9042": a scheme name in the reader's language
    // followed by a notation, and a second notation from a different shelf
    // order after that. Ordering the library by that string would order it by
    // the word "Dewey". `BookSort.ddc` is `min` of the scheme's filing key, in
    // SQL, over the whole table rather than over the page that has been
    // loaded: see `_shelf_order` in `backend/shelf.py`.
    const onSortChange = vi.fn<TableProps["onSortChange"]>();
    renderTable({
      books: [CATALOGUED()],
      columns: ["title", "callNumber"],
      onSortChange,
    });

    const header = screen.getByRole("columnheader", { name: /Call number/ });
    await userEvent.setup().click(within(header).getByRole("button"));

    expect(onSortChange).toHaveBeenCalledWith(BookSort.ddc);
    expect(onSortChange).toHaveBeenCalledTimes(1);
  });

  it("asks for the Library of Congress order when pressed again", async () => {
    // The defect this column had: one order over a cell that draws two
    // schemes. `BF75` files before `BF575` on a shelf and after it under a
    // Dewey rule, so an LCC library was reading a wrong order with nothing
    // saying so.
    const onSortChange = vi.fn<TableProps["onSortChange"]>();
    renderTable({
      books: [CATALOGUED()],
      columns: ["title", "callNumber"],
      sort: BookSort.ddc,
      onSortChange,
    });

    const header = screen.getByRole("columnheader", { name: /Call number/ });
    await userEvent.setup().click(within(header).getByRole("button"));

    expect(onSortChange).toHaveBeenCalledWith(BookSort.lcc);
  });

  it("comes back round to the Dewey order", async () => {
    // The cycle closes rather than stopping on the last scheme, which is what
    // a header offering one order already did.
    const onSortChange = vi.fn<TableProps["onSortChange"]>();
    renderTable({
      books: [CATALOGUED()],
      columns: ["title", "callNumber"],
      sort: BookSort.lcc,
      onSortChange,
    });

    const header = screen.getByRole("columnheader", { name: /Call number/ });
    await userEvent.setup().click(within(header).getByRole("button"));

    expect(onSortChange).toHaveBeenCalledWith(BookSort.ddc);
  });

  it("names the shelf it is reading", () => {
    // Two orders behind one header, and the rows are the only other evidence
    // of which is running. Without the name a reader cannot tell a Dewey order
    // from a Library of Congress one at all.
    renderTable({
      books: [CATALOGUED()],
      columns: ["title", "callNumber"],
      sort: BookSort.lcc,
    });

    expect(
      screen.getByRole("columnheader", { name: /Call number/ }),
    ).toHaveTextContent("Library of Congress");
  });

  it("names no scheme until it is the column ordering the list", () => {
    // A scheme drawn on an inactive header would read as a claim that the
    // library is already in that order.
    renderTable({
      books: [CATALOGUED()],
      columns: ["title", "callNumber"],
      sort: BookSort.title_asc,
    });

    const header = screen.getByRole("columnheader", { name: /Call number/ });

    expect(header).not.toHaveTextContent("Dewey");
    expect(header).not.toHaveTextContent("Library of Congress");
  });

  it("keeps the one order columns asking for the same one", async () => {
    // The property the cycle must not have broken. `author` offers ascending
    // only, so pressing it while it is active re-asks for it rather than
    // turning the column off.
    const onSortChange = vi.fn<TableProps["onSortChange"]>();
    renderTable({ sort: BookSort.author, onSortChange });

    const header = screen.getByRole("columnheader", { name: /Author/ });
    await userEvent.setup().click(within(header).getByRole("button"));

    expect(onSortChange).toHaveBeenCalledWith(BookSort.author);
  });

  it("draws the rows in the order it was given them", () => {
    // The other half of the same property: nothing here reorders anything, so
    // no rendered string can be the sort key even by accident. These two are
    // in the reverse of their Dewey order on purpose.
    renderTable({
      books: [
        makeBook({
          title: "Later on the shelf",
          classifications: [
            { scheme: ClassificationScheme.ddc, number: "823.912" },
          ],
        }),
        makeBook({
          title: "Earlier on the shelf",
          classifications: [
            { scheme: ClassificationScheme.ddc, number: "004" },
          ],
        }),
      ],
      columns: ["title", "callNumber"],
      sort: BookSort.ddc,
    });

    expect(
      screen
        .getAllByRole("row")
        .slice(1)
        .map((row) => row.textContent),
    ).toEqual([
      expect.stringContaining("Later on the shelf"),
      expect.stringContaining("Earlier on the shelf"),
    ]);
  });

  it("draws both when a cataloguer opens the table", () => {
    renderTable({
      books: [CATALOGUED()],
      columns: DEFAULT_COLUMNS.cataloguer,
    });

    for (const name of [/Call number/, /Subjects/]) {
      expect(screen.getByRole("columnheader", { name })).toBeInTheDocument();
    }
    // And the household's own columns are away, which is user story 2.
    expect(
      screen.queryByRole("columnheader", { name: /Ownership/ }),
    ).toBeNull();
    expect(
      screen.queryByRole("columnheader", { name: /Reading status/ }),
    ).toBeNull();
  });

  it("can still draw every column a cataloguer is offered", () => {
    renderTable({
      books: [CATALOGUED()],
      columns: AVAILABLE_COLUMNS.cataloguer,
    });

    expect(screen.getAllByRole("columnheader")).toHaveLength(
      AVAILABLE_COLUMNS.cataloguer.length,
    );
  });
});

describe("BookTable, paging", () => {
  it("offers the next page when there is one", async () => {
    const onLoadMore = vi.fn<TableProps["onLoadMore"]>();
    renderTable({ hasMore: true, onLoadMore });

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: /Load more/ }));

    expect(onLoadMore).toHaveBeenCalledOnce();
  });
});
