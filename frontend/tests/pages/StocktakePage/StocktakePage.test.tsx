/**
 * The stocktake screen: a shelf chosen, walked with a running count, each scan
 * sent once in batches, the report in its lists, and the result frozen at
 * close.
 */

import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import { installCamera } from "../../doubles/camera";
import { decodeFromStream, emitBarcode } from "../../doubles/zxing";
import { whileStorageRefuses } from "../../storageRefusal";

import {
  CollectionAccess,
  OwnershipStatus,
  StocktakeMatch,
  type StocktakeCandidateOut,
  type StocktakeCopyOut,
  type StocktakeOut,
  type StocktakeReportOut,
  type StocktakeSightingsIn,
  type StocktakeTickIn,
} from "../../../src/api/generated/model";
import StocktakePage from "../../../src/pages/StocktakePage";
import {
  createTestQueryClient,
  heldOpen,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../utils";
import { loadLazyImportsOf } from "../../lazyImports";

let api: MockApi;

function report(
  overrides: Partial<StocktakeReportOut> = {},
): StocktakeReportOut {
  return {
    sightings: 0,
    missing: [],
    on_loan: [],
    seen_while_out: [],
    unexpected: [],
    unknown: [],
    ...overrides,
  };
}

/** The Reserve collection, as a walk of it names it. */
const reserve = { id: 4, name: "Reserve", access: CollectionAccess.open };

function walk(overrides: Partial<StocktakeOut> = {}): StocktakeOut {
  return {
    id: 3,
    location: "Hall",
    started_at: "2026-11-27T10:00:00Z",
    closed_at: null,
    report: report(),
    ...overrides,
  };
}

/** The sightings each push to the walk carried, in order. */
function pushes(): StocktakeSightingsIn["sightings"][] {
  return api.calls
    .filter(
      (call) =>
        call.method === "POST" &&
        call.url.endsWith("/api/stocktakes/3/sightings"),
    )
    .map((call) => (call.body as StocktakeSightingsIn).sightings);
}

async function scan(...codes: string[]) {
  const user = userEvent.setup();
  // One code typed after another, the field looked up again for each, as a
  // wedge types them; chained rather than awaited in a loop, which the ratchet
  // holds to the files it names.
  await codes.reduce(
    (typed, code) =>
      typed.then(() =>
        user.type(
          screen.getByLabelText("Accession number or ISBN"),
          `${code}{Enter}`,
        ),
      ),
    Promise.resolve(),
  );
  return user;
}

/** The items of the report list drawn under `name`. */
async function list(name: string) {
  return within(await screen.findByRole("region", { name })).getAllByRole(
    "listitem",
  );
}

function renderWalk() {
  return renderWithProviders(<StocktakePage />, { route: "/stocktake?id=3" });
}

beforeEach(() => {
  api = mockApi();
  // The choice screen lists the collections beside the locations (ticket 824
  // phase 4); a test offering one stubs it again.
  api.on("/api/collections", { body: [] }, "GET");
  api.on("/api/stocktakes/3", { body: walk() }, "GET");
  api.on(
    "/api/stocktakes/3/sightings",
    { body: { id: 3, sightings: 1, added: 1 } },
    "POST",
  );
});

// The scanner's decoder loads on the first camera press; pay for that load here,
// not inside a test's waitFor (see lazyImports.ts).
beforeAll(() => loadLazyImportsOf("pages/StocktakePage/StocktakePage.tsx"));

describe("StocktakePage", () => {
  it("draws the scanning strip with stocktake as the current mode", () => {
    api.on("/api/books/locations", { body: [] });
    api.on(/\/api\/stocktakes$/, { body: [] }, "GET");
    renderWithProviders(<StocktakePage />, { route: "/stocktake" });

    const current = within(
      screen.getByRole("navigation", { name: "What a scan does here" }),
    )
      .getAllByRole("link")
      .filter((link) => link.getAttribute("aria-current") === "page");
    expect(current.map((link) => link.textContent)).toEqual(["Stocktake"]);
  });

  it("carries on a walk left open", async () => {
    api.on("/api/books/locations", {
      body: [{ name: "Hall", book_count: 4 }],
    });
    api.on(
      /\/api\/stocktakes$/,
      {
        body: [{ id: 3, location: "Hall", started_at: "2026-11-27T10:00:00Z" }],
      },
      "GET",
    );
    const { path } = renderWithProviders(<StocktakePage />, {
      route: "/stocktake",
    });
    await userEvent
      .setup()
      .click(await screen.findByRole("link", { name: /^Hall, started/ }));

    expect(path()).toBe("/stocktake?id=3");
    expect(
      await screen.findByRole("heading", { name: "Checking Hall" }),
    ).toBeInTheDocument();
  });

  it("starts a walk on the chosen shelf and carries its id in the address", async () => {
    api.on("/api/books/locations", {
      body: [{ name: "Hall", book_count: 4 }],
    });
    api.on(/\/api\/stocktakes$/, { body: [] }, "GET");
    api.on(/\/api\/stocktakes$/, { status: 201, body: walk() }, "POST");
    const { path } = renderWithProviders(<StocktakePage />, {
      route: "/stocktake",
    });
    const user = userEvent.setup();
    await user.selectOptions(
      await screen.findByLabelText("Shelf to check"),
      await screen.findByRole("option", { name: "Hall" }),
    );
    await user.click(screen.getByRole("button", { name: "Start checking" }));

    await waitFor(() => expect(path()).toBe("/stocktake?id=3"));
    expect(api.lastCall(/\/api\/stocktakes$/, "POST")?.body).toEqual({
      location: "Hall",
    });
    expect(
      await screen.findByRole("heading", { name: "Checking Hall" }),
    ).toBeInTheDocument();
  });

  it("starts a walk on a chosen collection by its id", async () => {
    api.on("/api/books/locations", {
      body: [{ name: "Hall", book_count: 4 }],
    });
    api.on("/api/collections", { body: [reserve] }, "GET");
    api.on(/\/api\/stocktakes$/, { body: [] }, "GET");
    api.on(
      /\/api\/stocktakes$/,
      { status: 201, body: walk({ location: null, collection: reserve }) },
      "POST",
    );
    api.on(
      "/api/stocktakes/3",
      { body: walk({ location: null, collection: reserve }) },
      "GET",
    );
    const { path } = renderWithProviders(<StocktakePage />, {
      route: "/stocktake",
    });
    const user = userEvent.setup();
    await user.selectOptions(
      await screen.findByLabelText("Shelf to check"),
      await screen.findByRole("option", { name: "Reserve" }),
    );
    await user.click(screen.getByRole("button", { name: "Start checking" }));

    await waitFor(() => expect(path()).toBe("/stocktake?id=3"));
    expect(api.lastCall(/\/api\/stocktakes$/, "POST")?.body).toEqual({
      collection_id: 4,
    });
  });

  it("names the collection a walk checks in its heading", async () => {
    api.on(
      "/api/stocktakes/3",
      { body: walk({ location: null, collection: reserve }) },
      "GET",
    );
    renderWalk();

    expect(
      await screen.findByRole("heading", {
        name: "Checking Reserve (collection)",
      }),
    ).toBeInTheDocument();
  });

  it("marks a location holding copies on a reserved or a restricted shelf where the server counts them", async () => {
    api.on("/api/books/locations", {
      body: [
        { name: "Hall", book_count: 4, reserved: 1, restricted: 2 },
        { name: "Loft", book_count: 2, reserved: 0, restricted: 1 },
        { name: "Attic", book_count: 1, reserved: null, restricted: null },
      ],
    });
    api.on(/\/api\/stocktakes$/, { body: [] }, "GET");
    renderWithProviders(<StocktakePage />, { route: "/stocktake" });

    expect(
      await screen.findByRole("option", {
        name: "Hall (not for loan, admins only)",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "Loft (admins only)" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Attic" })).toBeInTheDocument();
  });

  it("sends a scan as one sighting with a client id of its own", async () => {
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    await scan("9780306406157");

    await waitFor(() => expect(pushes()).toHaveLength(1));
    const [sighting] = pushes()[0]!;
    expect(pushes()[0]).toHaveLength(1);
    expect(sighting!.scanned).toBe("9780306406157");
    expect(sighting!.client_id).toMatch(/^[0-9a-f]{32}$/);
    expect(await screen.findByRole("status")).toHaveTextContent("Scanned: 1");
  });

  it("sends the scans taken while a push is out together in the next", async () => {
    const first = heldOpen();
    api.on("/api/stocktakes/3/sightings", first.respond, "POST");
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    await scan("9780306406157");
    await waitFor(() => expect(pushes()).toHaveLength(1));
    await scan("9780141036144", "9780141036144");

    expect(screen.getByRole("status")).toHaveTextContent("Not sent yet: 3");
    api.on(
      "/api/stocktakes/3/sightings",
      { body: { id: 3, sightings: 3, added: 2 } },
      "POST",
    );
    first.release({ body: { id: 3, sightings: 1, added: 1 } });

    await waitFor(() => expect(pushes()).toHaveLength(2));
    expect(pushes()[1]!.map((sighting) => sighting.scanned)).toEqual([
      "9780141036144",
      "9780141036144",
    ]);
  });

  it("sends a failed push again with the same client ids", async () => {
    api.on("/api/stocktakes/3/sightings", { status: 503, body: {} }, "POST");
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    const user = await scan("9780306406157");
    await screen.findByRole("button", { name: "Send them again" });

    api.on(
      "/api/stocktakes/3/sightings",
      { body: { id: 3, sightings: 1, added: 1 } },
      "POST",
    );
    await user.click(screen.getByRole("button", { name: "Send them again" }));

    await waitFor(() => expect(pushes()).toHaveLength(2));
    expect(pushes()[1]![0]!.client_id).toBe(pushes()[0]![0]!.client_id);
    await waitFor(() =>
      expect(screen.queryByRole("alert")).not.toBeInTheDocument(),
    );
  });

  it("says an unreadable code and sends nothing", async () => {
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    await scan("hello there");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That code is no accession number, ISBN or existing number a copy could carry.",
    );
    expect(pushes()).toEqual([]);
  });

  it("names a library card scanned on the walk and sends nothing", async () => {
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    await scan("41234567895");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That is a library card.",
    );
    expect(pushes()).toEqual([]);
  });

  it("draws each list of the report apart", async () => {
    api.on(
      "/api/stocktakes/3",
      {
        body: walk({
          report: report({
            sightings: 4,
            missing: [{ book_id: 1, title: "Missing one" }],
            on_loan: [{ book_id: 2, title: "Lent one" }],
            unexpected: [
              { book_id: 3, title: "Misfiled one", location: "Attic" },
            ],
            seen_while_out: [{ book_id: 4, title: "Returned one" }],
            unknown: ["9999999999999"],
          }),
        }),
      },
      "GET",
    );
    renderWalk();

    expect(
      (await list("Missing: expected here and not seen"))[0],
    ).toHaveTextContent("Missing one");
    expect((await list("Not seen, and out on loan"))[0]).toHaveTextContent(
      "Lent one",
    );
    expect(
      (await list("Seen here, though shelved elsewhere"))[0],
    ).toHaveTextContent(/Misfiled one.*Shelved at Attic/);
    expect(
      (
        await list(
          "Seen here, though recorded as on loan: a return never recorded",
        )
      )[0],
    ).toHaveTextContent("Returned one");
    expect(
      (await list("Codes no copy in this catalogue carries"))[0],
    ).toHaveTextContent("9999999999999");
    expect(
      screen.queryByRole("button", { name: "File these here" }),
    ).not.toBeInTheDocument();
  });

  it("marks a copy the walker chose from a search as found by search", async () => {
    api.on(
      "/api/stocktakes/3",
      {
        body: walk({
          report: report({
            sightings: 1,
            unexpected: [
              {
                book_id: 5,
                title: "Nachsommer",
                location: "Attic",
                matched_by: "search",
              },
            ],
          }),
        }),
      },
      "GET",
    );
    renderWalk();

    expect(
      (await list("Seen here, though shelved elsewhere"))[0],
    ).toHaveTextContent(/Nachsommer.*Found by search/);
  });

  it("shows the frozen report once closed, with nothing left to scan", async () => {
    api.on(
      "/api/stocktakes/3/close",
      {
        body: walk({
          closed_at: "2026-11-27T11:00:00Z",
          report: report({
            sightings: 2,
            missing: [{ book_id: 1, title: "Missing one" }],
          }),
        }),
      },
      "POST",
    );
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Close and keep the result" }));

    expect(
      await screen.findByRole("heading", {
        name: "Hall, checked on November 27, 2026",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Missing one")).toBeInTheDocument();
    expect(
      screen.queryByLabelText("Accession number or ISBN"),
    ).not.toBeInTheDocument();
  });
});

/** A refusal as `routers/stocktakes.py` answers it, with its `detail.code`. */
function refusedWith(status: number, code?: string) {
  api.on(
    "/api/stocktakes/3/sightings",
    { status, body: { detail: { message: "Refused.", code } } },
    "POST",
  );
}

/** The key `useSightings` keeps unsent scans under, as a test seeds it. */
const UNSENT_KEY = "endpaper.stocktake-unsent";

function kept(count: number) {
  return Array.from({ length: count }, (_, index) => ({
    scanned: "9780306406157",
    seen_at: "2026-11-27T10:00:00Z",
    client_id: `kept${index}`,
  }));
}

describe("a refusal that will not change", () => {
  it("draws a walk closed on another device closed, says what was not recorded and asks nothing again", async () => {
    refusedWith(409, "closed");
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    api.on(
      "/api/stocktakes/3",
      { body: walk({ closed_at: "2026-11-27T11:00:00Z" }) },
      "GET",
    );
    await scan("9780306406157");

    expect(
      await screen.findByRole("heading", {
        name: "Hall, checked on November 27, 2026",
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This walk was closed on another device. Scans not recorded: 1.",
    );
    expect(pushes()).toHaveLength(1);
  });

  it("lets the walker close a full walk with what was sent", async () => {
    refusedWith(409, "full");
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    await scan("9780306406157");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This walk takes no more scans",
    );
    expect(
      screen.queryByRole("button", { name: "Send them again" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Close and keep the result" }),
    ).toBeEnabled();
  });

  it("offers another shelf in place of a walk that is gone", async () => {
    refusedWith(404);
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    await scan("9780306406157");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This walk no longer exists. Scans not recorded: 1.",
    );
    expect(
      screen.getByRole("link", { name: "Check another shelf" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByLabelText("Accession number or ISBN"),
    ).not.toBeInTheDocument();
  });
});

describe("scans not yet sent", () => {
  it("are sent with the same client id after the page is drawn again", async () => {
    api.on("/api/stocktakes/3/sightings", { status: 503, body: {} }, "POST");
    const first = renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    await scan("9780306406157");
    await screen.findByRole("button", { name: "Send them again" });
    first.unmount();

    api.on(
      "/api/stocktakes/3/sightings",
      { body: { id: 3, sightings: 1, added: 1 } },
      "POST",
    );
    renderWalk();

    await waitFor(() => expect(pushes()).toHaveLength(2));
    expect(pushes()[1]![0]!.client_id).toBe(pushes()[0]![0]!.client_id);
  });

  it.each(["getItem", "setItem"] as const)(
    "are still sent while storage refuses %s",
    async (method) => {
      await whileStorageRefuses(method, async () => {
        renderWalk();
        await screen.findByRole("heading", { name: "Checking Hall" });
        await scan("9780306406157");

        await waitFor(() => expect(pushes()).toHaveLength(1));
      });
    },
  );

  it("go at most a batch's cap to a push", async () => {
    localStorage.setItem(UNSENT_KEY, JSON.stringify({ 3: kept(201) }));
    renderWalk();

    await waitFor(() => expect(pushes()).toHaveLength(2));
    expect(pushes().map((batch) => batch.length)).toEqual([200, 1]);
  });

  it("hold Close shut until they are sent", async () => {
    const push = heldOpen();
    api.on("/api/stocktakes/3/sightings", push.respond, "POST");
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    await scan("9780306406157");
    const close = screen.getByRole("button", {
      name: "Close and keep the result",
    });
    expect(close).toBeDisabled();

    push.release({ body: { id: 3, sightings: 1, added: 1 } });

    await waitFor(() => expect(close).toBeEnabled());
  });
});

describe("the scan field", () => {
  it("takes nothing while the walk is closing", async () => {
    const closing = heldOpen();
    api.on("/api/stocktakes/3/close", closing.respond, "POST");
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Close and keep the result" }));

    expect(screen.getByLabelText("Accession number or ISBN")).toBeDisabled();
    closing.release({ body: walk({ closed_at: "2026-11-27T11:00:00Z" }) });
    await screen.findByRole("heading", { name: /checked on/ });
  });

  it("is focused again after the scans are sent again", async () => {
    api.on("/api/stocktakes/3/sightings", { status: 503, body: {} }, "POST");
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    const user = await scan("9780306406157");
    await user.click(
      await screen.findByRole("button", { name: "Send them again" }),
    );

    expect(screen.getByLabelText("Accession number or ISBN")).toHaveFocus();
  });

  it("says a second unreadable code again", async () => {
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    await scan("hello there");
    const first = await screen.findByRole("alert");
    await scan("hello there");

    expect(screen.getByRole("alert")).not.toBe(first);
  });
});

describe("the camera", () => {
  beforeEach(() => {
    installCamera();
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-27T10:00:00Z"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("counts one code held in view as one scan, and the same code later as another", async () => {
    renderWalk();
    await screen.findByRole("heading", { name: "Checking Hall" });
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Use the camera" }));
    await waitFor(() => expect(decodeFromStream).toHaveBeenCalled());

    act(() => emitBarcode("9780306406157"));
    vi.setSystemTime(new Date("2026-11-27T10:00:02Z"));
    act(() => emitBarcode("9780306406157"));
    await waitFor(() => expect(pushes()).toHaveLength(1));
    await waitFor(() =>
      expect(screen.getByRole("status")).not.toHaveTextContent("Not sent yet"),
    );
    expect(pushes().flat()).toHaveLength(1);

    vi.setSystemTime(new Date("2026-11-27T10:00:06Z"));
    act(() => emitBarcode("9780306406157"));
    await waitFor(() => expect(pushes().flat()).toHaveLength(2));
  });
});

function found(overrides: Partial<StocktakeCandidateOut> = {}) {
  api.on(
    "/api/stocktakes/3/copies",
    {
      body: [
        {
          book_id: 5,
          title: "Der Nachsommer",
          accession: null,
          existing_number: "K-1931",
          location: "Attic",
          ...overrides,
        },
      ],
    },
    "GET",
  );
}

async function search(text: string) {
  const user = userEvent.setup();
  await user.type(
    await screen.findByLabelText(
      "A copy without a code: its title, author, ISBN or contents note",
    ),
    text,
  );
  await user.click(screen.getByRole("button", { name: "Search" }));
  return user;
}

describe("a copy without a code", () => {
  it("ticks the copy chosen from a search, sent once with a client id of its own", async () => {
    found();
    api.on(
      "/api/stocktakes/3/ticks",
      { body: { id: 3, sightings: 1, added: 1 } },
      "POST",
    );
    renderWalk();
    const user = await search("Nachsommer");

    const [copy] = await list("Find a copy without a code");
    await user.click(within(copy!).getByRole("button", { name: "Choose" }));

    expect(await within(copy!).findByText("Ticked as seen here")).toBeTruthy();
    const ticks = api.calls.filter((call) =>
      call.url.endsWith("/api/stocktakes/3/ticks"),
    );
    expect(ticks).toHaveLength(1);
    const tick = ticks[0]!.body as StocktakeTickIn;
    expect(tick.book_id).toBe(5);
    expect(tick.client_id).toMatch(/^[0-9a-f]{32}$/);
    expect(api.lastCall("/api/stocktakes/3/copies")?.url).toContain(
      "q=Nachsommer",
    );
  });

  it("shows the number a tick gave the chosen copy", async () => {
    found();
    api.on(
      "/api/stocktakes/3/ticks",
      { body: { id: 3, sightings: 1, added: 1 } },
      "POST",
    );
    renderWalk();
    const user = await search("Nachsommer");
    const [copy] = await list("Find a copy without a code");
    found({ accession: "200000052" });

    await user.click(within(copy!).getByRole("button", { name: "Choose" }));

    await waitFor(async () =>
      expect((await list("Find a copy without a code"))[0]).toHaveTextContent(
        "Number 200000052",
      ),
    );
  });

  it("reads the chosen copy's own record again after a tick", async () => {
    found();
    api.on(
      "/api/stocktakes/3/ticks",
      { body: { id: 3, sightings: 1, added: 1 } },
      "POST",
    );
    const queryClient = createTestQueryClient();
    // Kept with no observer, which the test client would otherwise collect.
    queryClient.setQueryDefaults(["/api/books/5"], { gcTime: Infinity });
    queryClient.setQueryData(["/api/books/5"], {});
    renderWithProviders(<StocktakePage />, {
      route: "/stocktake?id=3",
      queryClient,
    });
    const user = await search("Nachsommer");
    const [copy] = await list("Find a copy without a code");

    await user.click(within(copy!).getByRole("button", { name: "Choose" }));

    await waitFor(() =>
      expect(queryClient.getQueryState(["/api/books/5"])?.isInvalidated).toBe(
        true,
      ),
    );
  });

  it("says a copy without a number is numbered by choosing it", async () => {
    found();
    renderWalk();
    await search("Nachsommer");

    expect((await list("Find a copy without a code"))[0]).toHaveTextContent(
      /No number yet: choosing it gives one · Old number K-1931/,
    );
  });

  it("shows a numbered copy's number", async () => {
    found({ accession: "100000052", existing_number: null });
    renderWalk();
    await search("Nachsommer");

    expect((await list("Find a copy without a code"))[0]).toHaveTextContent(
      "Number 100000052",
    );
  });
});

describe("marking a copy lost or found from a walk", () => {
  const MISSING = "Missing: expected here and not seen";
  const UNEXPECTED = "Seen here, though shelved elsewhere";

  it("marks a missing copy lost and reads the walk again", async () => {
    withReport({ missing: [{ book_id: 1, title: "Missing one" }] });
    api.on("/api/books/1/lost", { body: { id: 1 } }, "POST");
    renderAsAdmin();
    const [line] = await list(MISSING);
    const reads = () =>
      api.calls.filter(
        (call) =>
          call.method === "GET" && call.url.endsWith("/api/stocktakes/3"),
      ).length;
    const before = reads();

    await userEvent
      .setup()
      .click(within(line!).getByRole("button", { name: "Mark lost" }));

    await waitFor(() => expect(reads()).toBeGreaterThan(before));
    expect(api.lastCall("/api/books/1/lost", "POST")).toBeDefined();
  });

  it("finds a lost copy seen on the shelf", async () => {
    withReport({
      unexpected: [
        {
          book_id: 5,
          title: "Lost one",
          location: "Attic",
          ownership: OwnershipStatus.lost,
        },
      ],
    });
    api.on("/api/books/5/found", { body: { id: 5 } }, "POST");
    renderAsAdmin();
    const [line] = await list(UNEXPECTED);

    await userEvent
      .setup()
      .click(within(line!).getByRole("button", { name: "Found" }));

    await waitFor(() =>
      expect(api.lastCall("/api/books/5/found", "POST")).toBeDefined(),
    );
  });

  it("offers nothing on a misfiled copy that is not lost, nor on one out on loan", async () => {
    withReport({
      unexpected: [{ book_id: 5, title: "Misfiled one", location: "Attic" }],
      on_loan: [{ book_id: 2, title: "Lent one" }],
    });
    renderAsAdmin();

    await list(UNEXPECTED);
    expect(
      screen.queryByRole("button", { name: "Found" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Mark lost" }),
    ).not.toBeInTheDocument();
  });

  it("offers a walker who is not an admin no mark", async () => {
    withReport({ missing: [{ book_id: 1, title: "Missing one" }] });
    renderWalk();

    await list(MISSING);
    expect(
      screen.queryByRole("button", { name: "Mark lost" }),
    ).not.toBeInTheDocument();
  });

  it("says a copy on a closed walk's frozen list was marked lost, offering it no more", async () => {
    withReport({ missing: [{ book_id: 1, title: "Missing one" }] }, true);
    api.on("/api/books/1/lost", { body: { id: 1 } }, "POST");
    renderAsAdmin();
    const [line] = await list(MISSING);

    await userEvent
      .setup()
      .click(within(line!).getByRole("button", { name: "Mark lost" }));

    expect(await within(line!).findByText("Marked lost")).toBeInTheDocument();
    expect(
      within(line!).queryByRole("button", { name: "Mark lost" }),
    ).not.toBeInTheDocument();
  });

  it("says a found copy is back on the shelf", async () => {
    withReport(
      {
        unexpected: [
          {
            book_id: 5,
            title: "Lost one",
            location: "Attic",
            ownership: OwnershipStatus.lost,
          },
        ],
      },
      true,
    );
    api.on("/api/books/5/found", { body: { id: 5 } }, "POST");
    renderAsAdmin();
    const [line] = await list(UNEXPECTED);

    await userEvent
      .setup()
      .click(within(line!).getByRole("button", { name: "Found" }));

    expect(
      await within(line!).findByText("Back on the shelf"),
    ).toBeInTheDocument();
  });

  it("shows a mark refused in the walk", async () => {
    withReport({ missing: [{ book_id: 1, title: "Missing one" }] });
    api.on(
      "/api/books/1/lost",
      {
        status: 409,
        body: { detail: { message: "x", code: "not_on_the_shelf" } },
      },
      "POST",
    );
    renderAsAdmin();
    const [line] = await list(MISSING);

    await userEvent
      .setup()
      .click(within(line!).getByRole("button", { name: "Mark lost" }));

    expect(
      await screen.findByText("Only a copy on the shelf can be marked lost."),
    ).toBeInTheDocument();
  });
});

const seenOut = (copy: Partial<StocktakeCopyOut>) => ({
  seen_while_out: [
    {
      book_id: 4,
      title: "Out one",
      matched_by: StocktakeMatch.label,
      loan_id: 7,
      ...copy,
    },
  ],
});

const returnButton = (line: HTMLElement) =>
  within(line).queryByRole("button", { name: "Return it now" });

describe("returning a copy seen while out", () => {
  const SEEN_WHILE_OUT =
    "Seen here, though recorded as on loan: a return never recorded";
  const RETURN = "/api/loans/7/return";

  it("returns the loan the walk saw by its id and reads the walk again", async () => {
    withReport(seenOut({}));
    api.on(RETURN, { body: { id: 7, book_id: 4, held: false } }, "PUT");
    renderWalk();
    const [line] = await list(SEEN_WHILE_OUT);
    const reads = () =>
      api.calls.filter(
        (call) =>
          call.method === "GET" && call.url.endsWith("/api/stocktakes/3"),
      ).length;
    const before = reads();

    await userEvent.setup().click(returnButton(line!)!);

    await waitFor(() => expect(reads()).toBeGreaterThan(before));
    expect(api.lastCall(RETURN, "PUT")).toBeDefined();
  });

  it("says on a closed walk's frozen list that the copy came back", async () => {
    withReport(seenOut({}), true);
    api.on(RETURN, { body: { id: 7, book_id: 4, held: false } }, "PUT");
    renderWalk();
    const [line] = await list(SEEN_WHILE_OUT);

    await userEvent.setup().click(returnButton(line!)!);

    expect(await within(line!).findByText("Returned")).toBeInTheDocument();
    expect(returnButton(line!)).not.toBeInTheDocument();
  });

  it("tells the walker a copy returned for a hold goes to Pickups", async () => {
    withReport(seenOut({}), true);
    api.on(RETURN, { body: { id: 7, book_id: 4, held: true } }, "PUT");
    renderWalk();
    const [line] = await list(SEEN_WHILE_OUT);

    await userEvent.setup().click(returnButton(line!)!);

    expect(
      await within(line!).findByText(
        "Returned and put aside for a hold: take it to Pickups",
      ),
    ).toBeInTheDocument();
  });

  it("offers no return on a copy an ISBN named, only its label to check", async () => {
    withReport(seenOut({ matched_by: StocktakeMatch.isbn, loan_id: null }));
    renderWalk();
    const [line] = await list(SEEN_WHILE_OUT);

    expect(
      within(line!).getByText("Matched by ISBN, check the label"),
    ).toBeInTheDocument();
    expect(returnButton(line!)).not.toBeInTheDocument();
  });

  it("offers no return once the loan the walk saw has closed", async () => {
    withReport(seenOut({ loan_id: null }), true);
    renderWalk();
    const [line] = await list(SEEN_WHILE_OUT);

    expect(returnButton(line!)).not.toBeInTheDocument();
  });

  it("offers no return on a copy missing or out on loan", async () => {
    withReport({
      missing: [{ book_id: 1, title: "Missing one", loan_id: 7 }],
      on_loan: [{ book_id: 2, title: "Lent one", loan_id: 8 }],
    });
    renderWalk();

    await list("Missing: expected here and not seen");
    expect(
      screen.queryByRole("button", { name: "Return it now" }),
    ).not.toBeInTheDocument();
  });

  it("shows a return refused", async () => {
    withReport(seenOut({}));
    api.on(
      RETURN,
      { status: 400, body: { detail: "Loan already returned" } },
      "PUT",
    );
    renderWalk();
    const [line] = await list(SEEN_WHILE_OUT);

    await userEvent.setup().click(returnButton(line!)!);

    expect(
      await screen.findByText("Loan already returned"),
    ).toBeInTheDocument();
  });
});

function withReport(overrides: Partial<StocktakeReportOut>, closed = false) {
  api.on(
    "/api/stocktakes/3",
    {
      body: walk({
        closed_at: closed ? "2026-11-27T11:00:00Z" : null,
        report: report({ sightings: 1, ...overrides }),
      }),
    },
    "GET",
  );
}

function renderAsAdmin() {
  return renderWithProviders(<StocktakePage isAdmin />, {
    route: "/stocktake?id=3",
  });
}
