/**
 * Tests for src/pages/PublicCataloguePage/PublicBookPage.tsx.
 *
 * One published record. The interesting half is the record it cannot draw: the
 * payload carries no member, no loan, no reading status and no price, so this
 * file asserts the shape of what arrives rather than trying to prove a negative
 * about the component. What proves the negative is
 * `backend/tests/schemas/test_public.py`, on the model that decides.
 */

import { QueryClient } from "@tanstack/react-query";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import fc from "fast-check";
import { Link, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { clearPatronToken, setPatronToken } from "../../../src/api/mutator";
import { Locale, type LibraryBookOut } from "../../../src/api/generated/model";
import { en, interpolate, type Translate } from "../../../src/i18n";
import PublicCataloguePage, {
  PublicBookPage,
} from "../../../src/pages/PublicCataloguePage";
import {
  publicFacts,
  type Fact,
} from "../../../src/pages/PublicCataloguePage/PublicBookPage";
import { answersOf } from "../../lib/schemaArbitrary";
import { holds, PROFILE, PROPERTY, witness } from "../../property";
import { forget, overSchema } from "../../schemaPage";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

let api: MockApi;

const RECORD = {
  id: 12,
  title: "Dune",
  subtitle: null,
  author: "Frank Herbert",
  authors: ["Frank Herbert"],
  publisher: "Chilton",
  year: 1965,
  isbn: "9780441013593",
  language: "en",
  page_count: 412,
  format: "paperback",
  series_name: "Dune",
  series_index: 1,
  description: "A desert planet.",
  cover_url: null,
  tags: [],
  categories: [],
  classifications: [
    { scheme: "ddc", number: "813.54", label: "American fiction" },
  ],
  record_origin: "loc",
};

beforeEach(() => {
  localStorage.clear();
  api = mockApi();
  api.on(/\/api\/public\/books\/12/, { body: RECORD });
  // The default answer: the library has not switched availability on.
  api.on(/\/api\/public\/books\/12\/availability/, {
    status: 404,
    body: { detail: "Not found" },
  });
});

function render() {
  // Through a `<Routes>`, because the page reads the id with `useParams` and a
  // component rendered outside a matched route sees no params at all.
  return renderWithProviders(
    <Routes>
      <Route path="/catalogue/:id" element={<PublicBookPage />} />
    </Routes>,
    { route: "/catalogue/12" },
  );
}

describe("PublicBookPage", () => {
  it("shows the record", async () => {
    render();
    expect(
      await screen.findByRole("heading", { name: "Dune" }),
    ).toBeInTheDocument();
  });

  it("draws the subtitle, the credit, the tags and the description", async () => {
    api.on(/\/api\/public\/books\/12/, {
      body: {
        ...RECORD,
        subtitle: "Book One",
        tags: [{ id: 3, name: "Space opera", category: "custom", key: null }],
      },
    });
    render();

    expect(await screen.findByText("Book One")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Frank Herbert" }).closest("p"),
    ).toHaveTextContent("by Frank Herbert");
    expect(screen.getByText("Space opera")).toBeInTheDocument();
    expect(screen.getByText("A desert planet.")).toBeInTheDocument();
  });

  it("draws the contents note under its own heading", async () => {
    api.on(/\/api\/public\/books\/12/, {
      body: { ...RECORD, contents_note: "Dune ; Dune Messiah" },
    });
    render();

    const heading = await screen.findByRole("heading", { name: "Contents" });
    expect(heading.nextElementSibling).toHaveTextContent("Dune ; Dune Messiah");
  });

  it("draws no contents heading for a record without a note", async () => {
    render();

    await screen.findByText("A desert planet.");
    expect(screen.queryByRole("heading", { name: "Contents" })).toBeNull();
  });

  it("says a book is on loan where the library shows it", async () => {
    api.on(/\/api\/public\/books\/12\/availability/, {
      body: { status: "on_loan" },
    });
    render();
    expect(await screen.findByText("On loan")).toBeInTheDocument();
  });

  it("says a book is not for loan where every copy is on a reserved shelf", async () => {
    api.on(/\/api\/public\/books\/12\/availability/, {
      body: { status: "not_for_loan" },
    });
    render();
    expect(await screen.findByText("Not for loan")).toBeInTheDocument();
  });

  it("draws the record and no availability while the library hides it", async () => {
    render();
    await screen.findByRole("heading", { name: "Dune" });
    expect(api.calls.some((call) => call.url.endsWith("/availability"))).toBe(
      true,
    );
    expect(screen.queryByText("On the shelf")).not.toBeInTheDocument();
    expect(screen.queryByText("On loan")).not.toBeInTheDocument();
  });

  it("shows a vendor's ebook as online, with its links and note and no availability", async () => {
    api.on(/\/api\/public\/books\/12/, {
      body: {
        ...RECORD,
        online_only: true,
        online_note: "Sign in with your library card.",
        online_links: [
          { url: "https://vendor.example.org/e1", label: null },
          { url: "javascript:alert(1)", label: "Sneaky" },
        ],
      },
    });
    render();

    expect(await screen.findByText("Online")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Read online" })).toHaveAttribute(
      "href",
      "https://vendor.example.org/e1",
    );
    expect(screen.queryByText("Sneaky")).toBeNull();
    expect(
      screen.getByText("Sign in with your library card."),
    ).toBeInTheDocument();
    expect(api.calls.some((call) => call.url.endsWith("/availability"))).toBe(
      false,
    );
  });
  it("reads the bibliographic facts as pairs", async () => {
    // A `<dl>`, so a screen reader says "ISBN, 978..." rather than two
    // unrelated strings. Asserted through the term, which only exists in one.
    render();
    expect(await screen.findByText("ISBN")).toBeInTheDocument();
    expect(screen.getByText("9780441013593")).toBeInTheDocument();
  });

  it("shows the classification, which is what library mode is for", async () => {
    render();
    expect(await screen.findByText("813.54")).toBeInTheDocument();
    expect(screen.getByText("American fiction")).toBeInTheDocument();
  });

  it("says a carrier is a carrier rather than a subject", async () => {
    // `#162`. A public record showing `CD-ROM` unmarked asserts that the book
    // is about CD-ROM, which is not what the catalogue said. The heading is
    // already public; the kind is what makes it read correctly.
    api.on(/\/api\/public\/books\/12/, {
      body: {
        ...RECORD,
        classifications: [
          {
            scheme: "gnd",
            number: "4139307-7",
            label: "CD-ROM",
            kind: "carrier",
          },
        ],
      },
    });
    render();

    expect(await screen.findByText("Carrier type")).toBeInTheDocument();
  });

  it("marks nothing on an ordinary subject", async () => {
    // Anti vacuity for the case above.
    render();

    expect(await screen.findByText("813.54")).toBeInTheDocument();
    expect(screen.queryByText("Carrier type")).not.toBeInTheDocument();
    expect(screen.queryByText("Content type")).not.toBeInTheDocument();
  });

  it("answers a book that is not published with the same not found", async () => {
    // The server answers 404 for a book that never existed, one in the trash
    // and one marked private alike, so that a stranger cannot count through
    // ids. A client that told them apart would give back what was withheld.
    api.on(/\/api\/public\/books\/12/, {
      status: 404,
      body: { detail: "Book not found" },
    });
    render();

    expect(await screen.findByText("Book not found.")).toBeInTheDocument();
  });

  it("offers a way back to the catalogue from a missing record", async () => {
    api.on(/\/api\/public\/books\/12/, {
      status: 404,
      body: { detail: "Book not found" },
    });
    render();

    expect(
      await screen.findByRole("link", { name: "Back to the catalogue" }),
    ).toHaveAttribute("href", "/catalogue");
  });
});

describe("PublicBookPage, its headings as links", () => {
  const TAGGED = {
    ...RECORD,
    authors: ["Frank Herbert", "Brian Herbert"],
    tags: [{ id: 3, name: "Space opera", category: "custom", key: null }],
  };

  beforeEach(() => {
    api.on(/\/api\/public\/books\/12/, { body: TAGGED });
  });

  it("links each author to the catalogue searched for that name", async () => {
    render();

    expect(
      await screen.findByRole("link", { name: "Brian Herbert" }),
    ).toHaveAttribute("href", "/catalogue?q=Brian+Herbert");
    expect(
      screen.getByRole("link", { name: "Frank Herbert" }).closest("p"),
    ).toHaveTextContent("by Frank Herbert, Brian Herbert");
  });

  it("links the series to the catalogue narrowed to it, whatever the number", async () => {
    render();

    expect(await screen.findByRole("link", { name: "Dune 1" })).toHaveAttribute(
      "href",
      "/catalogue?series=Dune",
    );
  });

  it("links a tag to the catalogue narrowed to it, and arrives with the tag named", async () => {
    // An empty listing, so the tag's name can only be the one the link carried.
    api.on(/\/api\/public\/books\?/, {
      body: { items: [], total: 0, page: 1, page_size: 24 },
    });
    renderWithProviders(
      <Routes>
        <Route path="/catalogue" element={<PublicCataloguePage />} />
        <Route path="/catalogue/:id" element={<PublicBookPage />} />
      </Routes>,
      { route: "/catalogue/12" },
    );

    const tag = await screen.findByRole("link", { name: "Space opera" });
    expect(tag).toHaveAttribute("href", "/catalogue?tags=3");
    await userEvent.click(tag);

    expect(await screen.findByLabelText("Tags")).toHaveDisplayValue(
      "Space opera",
    );
  });
});

const REQUESTS = /\/api\/patron\/requests/;

function refuse(code: string) {
  api.on(
    REQUESTS,
    { status: 409, body: { detail: { message: "Server words", code } } },
    "POST",
  );
}

async function ask() {
  await userEvent.click(
    await screen.findByRole("button", { name: "Ask for it at the desk" }),
  );
}

const WITHDRAW = /\/api\/patron\/requests\/withdraw/;

/** The patron's ask answered as a place in the title's queue. */
function queued(position: number) {
  api.on(
    REQUESTS,
    {
      status: 201,
      body: {
        requested_at: "2026-11-30T10:00:00Z",
        in_building: false,
        outcome: "hold",
        position,
      },
    },
    "POST",
  );
}

function filed() {
  api.on(
    REQUESTS,
    { status: 201, body: { requested_at: "2026-11-30T10:00:00Z" } },
    "POST",
  );
}

describe("PublicBookPage for a signed in patron", () => {
  beforeEach(() => {
    setPatronToken("patron-jwt");
  });

  afterEach(() => {
    clearPatronToken();
  });

  it("offers no button to a reader who is not a signed in patron", async () => {
    clearPatronToken();
    render();
    await screen.findByRole("heading", { name: "Dune" });
    expect(
      screen.queryByRole("button", { name: "Ask for it at the desk" }),
    ).not.toBeInTheDocument();
  });

  it("offers to join the queue where the library shows every copy out", async () => {
    api.on(/\/api\/public\/books\/12\/availability/, {
      body: { status: "on_loan" },
    });
    queued(1);
    render();

    await userEvent.click(
      await screen.findByRole("button", { name: "Join the queue" }),
    );

    expect(api.lastCall(REQUESTS, "POST")?.body).toEqual({ book_id: 12 });
  });

  it("shows a reader who is not signed in no button and no count where every copy is out", async () => {
    clearPatronToken();
    api.on(/\/api\/public\/books\/12\/availability/, {
      body: { status: "on_loan" },
    });
    render();

    expect(await screen.findByText("On loan")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /queue|ask/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/in line|waiting/i)).not.toBeInTheDocument();
    expect(api.calls.some((call) => call.url.includes("/api/patron/"))).toBe(
      false,
    );
  });

  it("asks for the record's title and says it will be put aside", async () => {
    api.on(
      REQUESTS,
      { status: 201, body: { requested_at: "2026-11-30T10:00:00Z" } },
      "POST",
    );
    render();
    await ask();

    expect(
      await screen.findByText(
        "Asked for. It will be put aside for you at the desk.",
      ),
    ).toBeInTheDocument();
    expect(api.lastCall(REQUESTS, "POST")?.body).toEqual({ book_id: 12 });
    expect(
      screen.queryByRole("button", { name: "Ask for it at the desk" }),
    ).not.toBeInTheDocument();
  });

  it("tells the patron who asked that the copy put aside is read in the room", async () => {
    api.on(
      REQUESTS,
      {
        status: 201,
        body: { requested_at: "2026-11-30T10:00:00Z", in_building: true },
      },
      "POST",
    );
    render();
    await ask();

    expect(
      await screen.findByText(
        "Asked for. A copy will be put aside for you at the desk, to read in the reading room on the day it is collected.",
      ),
    ).toBeInTheDocument();
  });

  it("says a title already asked for is, and offers no second ask", async () => {
    refuse("already_requested");
    render();
    await ask();

    expect(
      await screen.findByText("You have already asked for this title."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Ask for it at the desk" }),
    ).not.toBeInTheDocument();
  });

  it.each([
    ["card_expired", "Your library card has expired. Please see the desk."],
    [
      "fee_blocked",
      "There are fees to settle on your card. Please see the desk.",
    ],
    [
      "request_limit",
      "You have reached your limit of open requests. Please see the desk.",
    ],
    ["already_has_it", "You have this title out already."],
    ["not_holdable", "This title is not lent, so it cannot be asked for."],
    ["no_copy_in", "No copy of this title can be put aside just now."],
    ["something_new", "The request did not go through. Please try again."],
  ])(
    "words the refusal %s in its own words and stays askable",
    async (code, words) => {
      refuse(code);
      render();
      await ask();

      expect(await screen.findByText(words)).toBeInTheDocument();
      expect(
        screen.getByRole("button", { name: "Ask for it at the desk" }),
      ).toBeInTheDocument();
    },
  );

  it("rereads the availability once the title is asked for", async () => {
    api.on(/\/api\/public\/books\/12\/availability/, {
      body: { status: "on_shelf" },
    });
    filed();
    render();
    await screen.findByText("On the shelf");
    api.on(/\/api\/public\/books\/12\/availability/, {
      body: { status: "on_loan" },
    });
    await ask();

    expect(await screen.findByText("On loan")).toBeInTheDocument();
  });

  it("withdraws a request asked for and offers the ask again", async () => {
    filed();
    api.on(WITHDRAW, { status: 204, body: null }, "POST");
    render();
    await ask();
    await userEvent.click(
      await screen.findByRole("button", { name: "Withdraw the request" }),
    );

    expect(
      await screen.findByText("Withdrawn. The copy is back for others."),
    ).toBeInTheDocument();
    expect(api.lastCall(WITHDRAW, "POST")?.body).toEqual({ book_id: 12 });
    expect(
      screen.getByRole("button", { name: "Ask for it at the desk" }),
    ).toBeInTheDocument();
  });

  it("says a withdrawal that did not go through and keeps the withdraw", async () => {
    refuse("already_requested");
    api.on(
      WITHDRAW,
      { status: 404, body: { detail: "No request for this title" } },
      "POST",
    );
    render();
    await ask();
    await userEvent.click(
      await screen.findByRole("button", { name: "Withdraw the request" }),
    );

    expect(
      await screen.findByText(
        "The request did not go through. Please try again.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Withdraw the request" }),
    ).toBeInTheDocument();
  });

  it("carries no answer over to the next record", async () => {
    api.on(/\/api\/public\/books\/13/, {
      body: { ...RECORD, id: 13, title: "Dune Messiah" },
    });
    api.on(/\/api\/public\/books\/13\/availability/, {
      status: 404,
      body: { detail: "Not found" },
    });
    filed();
    renderWithProviders(
      <>
        <Link to="/catalogue/13">Next record</Link>
        <Routes>
          <Route path="/catalogue/:id" element={<PublicBookPage />} />
        </Routes>
      </>,
      { route: "/catalogue/12" },
    );
    await ask();
    await screen.findByText(
      "Asked for. It will be put aside for you at the desk.",
    );
    await userEvent.click(screen.getByRole("link", { name: "Next record" }));
    await screen.findByRole("heading", { name: "Dune Messiah" });

    expect(
      screen.queryByText(
        "Asked for. It will be put aside for you at the desk.",
      ),
    ).not.toBeInTheDocument();
  });

  it("tells a patron who joined the queue their own place in line", async () => {
    queued(3);
    render();
    await ask();

    expect(
      await screen.findByText(
        "Every copy is out. You are number 3 in line, and a copy is put aside for you at the desk when one comes back.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Withdraw the request" }),
    ).toBeInTheDocument();
  });

  it("says the patron left the queue once they withdraw a place in it", async () => {
    queued(3);
    api.on(WITHDRAW, { status: 204, body: null }, "POST");
    render();
    await ask();
    await userEvent.click(
      await screen.findByRole("button", { name: "Withdraw the request" }),
    );

    expect(
      await screen.findByText("You have left the queue."),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Withdrawn. The copy is back for others."),
    ).not.toBeInTheDocument();
  });

  it("claims neither a copy nor a place for a withdrawal after a refused ask", async () => {
    refuse("already_requested");
    api.on(WITHDRAW, { status: 204, body: null }, "POST");
    render();
    await ask();
    await userEvent.click(
      await screen.findByRole("button", { name: "Withdraw the request" }),
    );

    expect(
      await screen.findByText("Your request is withdrawn."),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Withdrawn. The copy is back for others."),
    ).not.toBeInTheDocument();
  });

  it("asks for the patron's Waiting list again once the title is asked for", async () => {
    queued(1);
    // Kept with no observer, which the test client's `gcTime: 0` would drop.
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: Infinity } },
    });
    queryClient.setQueryData(["/api/patron/holds"], { waiting: [] });
    renderWithProviders(
      <Routes>
        <Route path="/catalogue/:id" element={<PublicBookPage />} />
      </Routes>,
      { route: "/catalogue/12", queryClient },
    );
    await ask();
    await screen.findByText(/You are number 1 in line/);

    expect(
      queryClient.getQueryState(["/api/patron/holds"])?.isInvalidated,
    ).toBe(true);
  });

  it("words the place in line in German for a German reader", async () => {
    queued(2);
    renderWithProviders(
      <Routes>
        <Route path="/catalogue/:id" element={<PublicBookPage />} />
      </Routes>,
      { route: "/catalogue/12", locale: Locale.de },
    );
    await userEvent.click(
      await screen.findByRole("button", {
        name: "An der Theke zurücklegen lassen",
      }),
    );

    expect(
      await screen.findByText(
        "Alle Exemplare sind ausgeliehen. Platz 2 in der Warteschlange; sobald ein Exemplar zurückkommt, wird es an der Theke zurückgelegt.",
      ),
    ).toBeInTheDocument();
  });

  it("words a refusal in German for a German reader", async () => {
    refuse("request_limit");
    renderWithProviders(
      <Routes>
        <Route path="/catalogue/:id" element={<PublicBookPage />} />
      </Routes>,
      { route: "/catalogue/12", locale: Locale.de },
    );
    await userEvent.click(
      await screen.findByRole("button", {
        name: "An der Theke zurücklegen lassen",
      }),
    );

    expect(
      await screen.findByText(
        "Das Limit für offene Anfragen ist erreicht. Bitte an der Theke fragen.",
      ),
    ).toBeInTheDocument();
  });
});

const REPORTS = /\/api\/patron\/reports/;

async function writeAReport(words: string) {
  await userEvent.click(
    await screen.findByRole("button", {
      name: "Report a problem with this record",
    }),
  );
  await userEvent.type(
    screen.getByLabelText("What is wrong with this record?"),
    words,
  );
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
}

describe("PublicBookPage, a patron reporting a problem with the record", () => {
  beforeEach(() => {
    setPatronToken("patron-jwt");
  });

  afterEach(() => {
    clearPatronToken();
  });

  it("sends the trimmed words on this record and says only that the library has been told", async () => {
    api.on(REPORTS, { status: 204 }, "POST");
    render();
    await writeAReport("  The year is 1966.  ");

    expect(
      await screen.findByText("Thank you, the library has been told."),
    ).toBeInTheDocument();
    expect(api.lastCall(REPORTS, "POST")?.body).toEqual({
      book_id: 12,
      body: "The year is 1966.",
    });
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("keeps the words and asks to try again when the report is refused", async () => {
    api.on(
      REPORTS,
      { status: 429, body: { detail: "Too many reports" } },
      "POST",
    );
    render();
    await writeAReport("Wrong cover");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The report did not go through. Please try again.",
    );
    expect(
      screen.getByLabelText("What is wrong with this record?"),
    ).toHaveValue("Wrong cover");
  });

  it("offers no report to a reader who is not a signed in patron", async () => {
    clearPatronToken();
    render();
    await screen.findByRole("heading", { name: "Dune" });

    expect(
      screen.queryByRole("button", {
        name: "Report a problem with this record",
      }),
    ).not.toBeInTheDocument();
  });
});

/** The English catalogue, as the page's own translator reads it. */
const english: Translate = (key, params) =>
  interpolate(en[key], params ?? {}, Locale.en);

function factsOf(overrides: Partial<LibraryBookOut> = {}): Fact[] {
  return publicFacts({ ...RECORD, ...overrides } as LibraryBookOut, english);
}

describe("publicFacts", () => {
  it("lists every fact a full record carries, in the page's order", () => {
    expect(factsOf()).toEqual([
      ["ISBN", "9780441013593"],
      ["Publisher", "Chilton"],
      ["Year", "1965"],
      ["Language", "en"],
      ["Pages", "412"],
      ["Format", "Paperback"],
      ["Series", "Dune 1", { to: "/catalogue?series=Dune" }],
      ["Record source", "Library of Congress"],
    ]);
  });

  it("draws every place the title stands on one location line", () => {
    expect(factsOf({ locations: ["SHELF 12", "SHELF 14"] })).toContainEqual([
      "Location",
      "SHELF 12, SHELF 14",
    ]);
  });

  it("draws no location line for a title no held copy places", () => {
    expect(factsOf({ locations: [] }).map(([label]) => label)).not.toContain(
      "Location",
    );
  });

  it("draws no location line for a record without the key", () => {
    expect(factsOf().map(([label]) => label)).not.toContain("Location");
  });

  it("draws each held copy's call number on one line", () => {
    expect(
      factsOf({ call_numbers: [{ prefix: "REF", number: "920 SMI" }] }),
    ).toContainEqual(["Call number", "REF 920 SMI"]);
  });

  it("draws a copy with no own number under the title's class number, as the station does", () => {
    expect(
      factsOf({ call_numbers: [{ prefix: "REF", number: null }] }),
    ).toContainEqual(["Call number", "REF Dewey 813.54"]);
  });

  it("leaves out a fact the record does not carry", () => {
    expect(
      factsOf({
        isbn: null,
        publisher: "",
        year: null,
        language: null,
        page_count: undefined,
        format: null,
        series_name: null,
        record_origin: null,
      }),
    ).toEqual([["Record source", "Unknown"]]);
  });

  it("names the origin of a record nobody recorded as unknown, not absent", () => {
    // Every row older than the column is null; leaving the line out would read
    // as a record with no source rather than one whose source was never asked.
    expect(factsOf({ record_origin: null })).toContainEqual([
      "Record source",
      "Unknown",
    ]);
  });

  it("leaves out a year of zero, which is no year a book can be stored with", () => {
    const facts = factsOf({ year: 0 });

    expect(facts.map(([label]) => label)).not.toContain("Year");
  });

  it("lists a page count of zero rather than leaving it out", () => {
    expect(factsOf({ page_count: 0 })).toContainEqual(["Pages", "0"]);
  });

  it("names a series without a number when it has none", () => {
    expect(factsOf({ series_index: null })).toContainEqual([
      "Series",
      "Dune",
      { to: "/catalogue?series=Dune" },
    ]);
  });
});

/** A record's field, or `undefined` for an answer that is not a record. */
const field = (body: unknown, key: string) =>
  (body as Record<string, unknown> | undefined)?.[key];

describe("PublicBookPage over any answer the schema permits", () => {
  // What the page's hooks are handed is drawn from `openapi.json`, per
  // request. `tests/schemaPage.tsx` holds what the page may not do, and, since
  // this page renders to a visitor with no account, that it asks for nothing
  // the document requires an account for, whatever it is sent.
  it("is drawn an error body, a null fact and a classified record", async () => {
    await witness(answersOf("get_public_book"), {
      "is an error body": (answer) => answer.status === 422,
      "is a record whose year is null": (answer) =>
        answer.status === 200 && field(answer.body, "year") === null,
      "is a record with a classification": (answer) =>
        answer.status === 200 &&
        ((field(answer.body, "classifications") as unknown[] | undefined)
          ?.length ?? 0) > 0,
    });
  });

  it("neither throws nor shows a value nobody can name", PROPERTY, async () => {
    expect(
      await holds(
        fc.gen(),
        async (answers) => {
          try {
            const rendered = await overSchema(
              <Routes>
                <Route path="/catalogue/:id" element={<PublicBookPage />} />
              </Routes>,
              answers,
              { route: "/catalogue/12", anonymous: true },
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
        },
      ),
    ).toBe(PROFILE.runs);
  });
});

const LIST = "/api/patron/list";

/** The patron's list answering the title kept as entry 31. */
function keeps() {
  api.on(
    LIST,
    {
      body: {
        id: 31,
        title: "Dune",
        author: "Frank Herbert",
        added_at: "2026-12-01T10:00:00Z",
      },
    },
    "POST",
  );
}

describe("PublicBookPage, keeping the title on a patron's own list", () => {
  beforeEach(() => {
    setPatronToken("patron-jwt");
  });

  afterEach(() => {
    clearPatronToken();
  });

  it("offers a reader who is not a signed in patron no list button", async () => {
    clearPatronToken();
    render();
    await screen.findByRole("heading", { name: "Dune" });

    expect(
      screen.queryByRole("button", { name: "Add to my list" }),
    ).not.toBeInTheDocument();
  });

  it("keeps the record's title on the list and says so", async () => {
    keeps();
    render();

    await userEvent.click(
      await screen.findByRole("button", { name: "Add to my list" }),
    );

    expect(await screen.findByText("On your list.")).toBeInTheDocument();
    expect(api.lastCall(LIST, "POST")?.body).toEqual({ book_id: 12 });
  });

  it("takes the title kept off the list again by its entry", async () => {
    keeps();
    api.on(`${LIST}/31`, { status: 204, body: null }, "DELETE");
    render();
    await userEvent.click(
      await screen.findByRole("button", { name: "Add to my list" }),
    );

    await userEvent.click(
      await screen.findByRole("button", { name: "Remove from my list" }),
    );

    expect(
      await screen.findByText("Removed from your list."),
    ).toBeInTheDocument();
    expect(api.lastCall(`${LIST}/31`, "DELETE")).toBeDefined();
    expect(
      screen.getByRole("button", { name: "Add to my list" }),
    ).toBeInTheDocument();
  });

  it("reads a removal of an entry already gone as removed", async () => {
    keeps();
    api.on(
      `${LIST}/31`,
      { status: 404, body: { detail: "Not on your list." } },
      "DELETE",
    );
    render();
    await userEvent.click(
      await screen.findByRole("button", { name: "Add to my list" }),
    );

    await userEvent.click(
      await screen.findByRole("button", { name: "Remove from my list" }),
    );

    expect(
      await screen.findByText("Removed from your list."),
    ).toBeInTheDocument();
  });

  it("says a full list, and keeps offering to add", async () => {
    api.on(
      LIST,
      {
        status: 409,
        body: {
          detail: {
            message: "Your list is full. Remove a title to keep another.",
            code: "list_full",
          },
        },
      },
      "POST",
    );
    render();

    await userEvent.click(
      await screen.findByRole("button", { name: "Add to my list" }),
    );

    expect(
      await screen.findByText(
        "Your list is full. Remove a title to keep another.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Add to my list" }),
    ).toBeInTheDocument();
  });

  it("asks for the patron's own list again once the title is kept", async () => {
    keeps();
    // Kept with no observer, which the test client's `gcTime: 0` would drop.
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: Infinity } },
    });
    queryClient.setQueryData([LIST], { titles: [] });
    renderWithProviders(
      <Routes>
        <Route path="/catalogue/:id" element={<PublicBookPage />} />
      </Routes>,
      { route: "/catalogue/12", queryClient },
    );
    await userEvent.click(
      await screen.findByRole("button", { name: "Add to my list" }),
    );
    await screen.findByText("On your list.");

    expect(queryClient.getQueryState([LIST])?.isInvalidated).toBe(true);
  });

  it("words the button in German for a German reader", async () => {
    renderWithProviders(
      <Routes>
        <Route path="/catalogue/:id" element={<PublicBookPage />} />
      </Routes>,
      { route: "/catalogue/12", locale: Locale.de },
    );

    expect(
      await screen.findByRole("button", { name: "Auf die eigene Liste" }),
    ).toBeInTheDocument();
  });
});
