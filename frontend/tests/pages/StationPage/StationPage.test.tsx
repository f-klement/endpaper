/**
 * Tests for src/pages/StationPage/StationPage.tsx: every call the station's
 * screen can make is one the server lets a station's token make.
 *
 * **Why this matters more than an ordinary 401.** The client ends the session
 * on any 401, so one call to a route the server does not mark `station_route`
 * drops every station to the ended screen the first time it is used, with
 * every other test green. The backend pins the marked set by equality, which
 * catches a widening; this catches the other drift, the screen reaching a
 * route the set does not hold. The marks reach here as `x-station` in the
 * committed schema (`main._mark_station_operations`).
 *
 * **How it reads the screen.** Only a `hooks.ts` imports from the generated
 * endpoints, a house rule, so the calls reachable are those of the hooks
 * modules the screen reaches. Every endpoint import of a module inside the
 * station's and the scan page's folders counts, and so does every module those
 * import or re-export from, followed whole, since a shared component such as
 * one under `pages/components/` can call a hook too. A hooks module outside
 * the folders is the exception: it counts by name, the bodies of the functions
 * imported from it and of the module's own functions those bodies name,
 * followed to a fixed point. Walking one whole would charge the screen with
 * every route a sibling page's hook calls.
 *
 * Said out loud so nobody trusts it as total: the shell around the screen
 * (`useSession` in `App.tsx`) is not walked, a call spelt through the
 * mutator's fetcher by hand is not seen, a function reached through an alias
 * or a value rather than by its name is missed, a hooks module re-exported
 * whole by `export *` names nothing, a hook one hooks module imports from
 * another is not followed by name, and a dynamic `import()` is not followed.
 * That last one is live in `ScanPage/hooks.ts`, whose dynamic imports all land
 * in `lib/`, which is pure and barred from the endpoints by the same house
 * rule, so only a hand spelt fetch could hide there.
 */

import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import StationPage from "../../../src/pages/StationPage";
import { installCamera } from "../../doubles/camera";
import { installWebUsb } from "../../doubles/webUsb";
import { committedSchema } from "../../committedSchema";
import { sourceModules } from "../../sourceModules";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

/** The folders whose every endpoint import a station can reach. */
const STATION_FOLDERS = ["pages/StationPage/", "pages/ScanPage/"];

/**
 * Operations the screen reaches that answer without a session, so a
 * station's token is never asked about. Each is pinned in the backend's
 * `UNAUTHENTICATED` (`tests/test_nothing_private_leaves.py`) too.
 */
const ANSWERED_WITHOUT_A_SESSION: Record<string, string> = {
  get_feature_flags:
    "which features this library turned on, read by the scan page's mode",
  redeem_station: "the device spending its code, before it holds any token",
  get_public_legal_pages:
    "the legal links' read, reached through the `pages/components` barrel; no station screen draws the footer",
};

const IMPORT = /^import\s+(?:type\s+)?([^;]*?)\s+from\s+"([^"]+)";/gm;
/** A barrel's re-export; the clause is held to braces or a star, so the match
 * cannot run from an `export function` to a later statement's `from`. */
const RE_EXPORT =
  /^export\s+(?:type\s+)?(\{[^}]*\}|\*(?:\s+as\s+\w+)?)\s+from\s+"([^"]+)";/gm;
const GENERATED_ENDPOINTS = /\/api\/generated\/endpoints\//;

interface Reached {
  /** Endpoint names imported by a module the screen reaches, as `module: name`. */
  names: Set<string>;
}

function resolve(
  from: string,
  specifier: string,
  modules: Record<string, string>,
): string | null {
  if (!specifier.startsWith(".")) return null;
  const parts = from.split("/").slice(0, -1);
  for (const part of specifier.split("/")) {
    if (part === "..") parts.pop();
    else if (part !== ".") parts.push(part);
  }
  const base = parts.join("/");
  for (const candidate of [
    base,
    `${base}.ts`,
    `${base}.tsx`,
    `${base}/index.ts`,
    `${base}/index.tsx`,
  ])
    if (candidate in modules) return candidate;
  return null;
}

/** The bound names of an import clause: `{ a, b as c }`, a default, or both. */
function importedNames(clause: string): string[] {
  const names: string[] = [];
  const braces = /\{([^}]*)\}/.exec(clause);
  if (braces)
    for (const item of braces[1]!.split(",")) {
      const name = item
        .replace(/^\s*type\s+/, "")
        .split(/\s+as\s+/)[0]!
        .trim();
      if (name !== "") names.push(name);
    }
  const outside = clause
    .replace(/\{[^}]*\}/, "")
    .replace(/,/g, " ")
    .trim();
  if (outside !== "" && !outside.startsWith("*")) names.push(outside);
  return names;
}

function importsOf(source: string): { names: string[]; specifier: string }[] {
  return [...source.matchAll(IMPORT), ...source.matchAll(RE_EXPORT)].map(
    (match) => ({
      names: importedNames(match[1]!),
      specifier: match[2]!,
    }),
  );
}

/** Each top level function or const of a module, by name, as its text. */
function topLevelBodies(source: string): Map<string, string> {
  const starts = [
    ...source.matchAll(
      /^(?:export\s+)?(?:async\s+)?(?:function|const)\s+([A-Za-z0-9_]+)/gm,
    ),
  ];
  const bodies = new Map<string, string>();
  starts.forEach((match, index) => {
    const end = starts[index + 1]?.index ?? source.length;
    bodies.set(match[1]!, source.slice(match.index, end));
  });
  return bodies;
}

/** The endpoint names `wanted` reach in a shared hooks module, by name. */
function reachedByName(source: string, wanted: string[]): string[] {
  const endpoints = new Set(
    importsOf(source)
      .filter(({ specifier }) => GENERATED_ENDPOINTS.test(specifier))
      .flatMap(({ names }) => names),
  );
  const bodies = topLevelBodies(source);
  const seen = new Set<string>();
  const found = new Set<string>();
  const queue = [...wanted];
  while (queue.length > 0) {
    const name = queue.pop()!;
    if (seen.has(name)) continue;
    seen.add(name);
    const body = bodies.get(name) ?? "";
    for (const identifier of body.match(/\b[A-Za-z_][A-Za-z0-9_]*\b/g) ?? []) {
      if (endpoints.has(identifier)) found.add(identifier);
      else if (bodies.has(identifier) && !seen.has(identifier))
        queue.push(identifier);
    }
  }
  return [...found];
}

function inFolder(path: string): boolean {
  return STATION_FOLDERS.some((folder) => path.startsWith(folder));
}

/** Every generated endpoint name the station's screen can reach. */
function reached(): Reached {
  const modules = sourceModules();
  const names = new Set<string>();
  const queue = Object.keys(modules).filter(inFolder);
  const visited = new Set<string>();
  while (queue.length > 0) {
    const path = queue.pop()!;
    if (visited.has(path)) continue;
    visited.add(path);
    for (const { names: bound, specifier } of importsOf(modules[path]!)) {
      if (GENERATED_ENDPOINTS.test(specifier)) {
        for (const name of bound) names.add(name);
        continue;
      }
      const target = resolve(path, specifier, modules);
      if (target === null) continue;
      if (inFolder(target) || !target.endsWith("hooks.ts")) queue.push(target);
      else
        for (const name of reachedByName(modules[target]!, bound))
          names.add(name);
    }
  }
  return { names };
}

function pascal(operationId: string): string {
  return operationId.replace(/(^|_)([a-z0-9])/g, (_, __, letter: string) =>
    letter.toUpperCase(),
  );
}

/** The generated names that call an operation, mapped to its id. */
function callers(): Map<string, string> {
  const map = new Map<string, string>();
  for (const methods of Object.values(committedSchema().paths))
    for (const operation of Object.values(methods)) {
      const id = operation.operationId;
      const upper = pascal(id);
      const lower = upper[0]!.toLowerCase() + upper.slice(1);
      for (const name of [
        `use${upper}`,
        `use${upper}Infinite`,
        lower,
        `get${upper}Url`,
      ])
        map.set(name, id);
    }
  return map;
}

/** The generated names that build a key or options and call nothing. */
const CALLS_NOTHING =
  /^get[A-Z][A-Za-z0-9]*(QueryKey|InfiniteQueryKey|QueryOptions|InfiniteQueryOptions|MutationOptions)$/;

function marked(): Set<string> {
  const ids = new Set<string>();
  for (const methods of Object.values(committedSchema().paths))
    for (const operation of Object.values(methods))
      if (
        (operation as unknown as Record<string, unknown>)["x-station"] === true
      )
        ids.add(operation.operationId);
  return ids;
}

describe("the station's screen", () => {
  it("calls only routes a station's token may call", () => {
    const map = callers();
    const allowed = marked();
    const refused: string[] = [];
    for (const name of reached().names) {
      if (CALLS_NOTHING.test(name)) continue;
      const id = map.get(name);
      if (id === undefined)
        refused.push(`${name}: names no operation this rule knows`);
      else if (!allowed.has(id) && !(id in ANSWERED_WITHOUT_A_SESSION))
        refused.push(`${name}: ${id} is not marked \`station_route\``);
    }
    expect(refused.toSorted()).toEqual([]);
  });

  it("reads the screen at all", () => {
    // A walk that found nothing would pass the rule above over an empty set.
    const ids = new Set(
      [...reached().names].map((name) => callers().get(name)).filter(Boolean),
    );
    expect(ids).toContain("scan_add");
    expect(ids).toContain("leave_station");
    expect(ids).toContain("desk_return");
    expect(ids).toContain("add_sightings");
    expect(ids).toContain("get_feature_flags");
    expect(ids).toContain("list_visit_books");
  });

  it("finds the marks in the committed schema", () => {
    // Thirty one on 2026-11-29, the size of the backend's `STATION_ROUTES`:
    // the stocktake's seven routes joined it by the owner's Q3 of ticket 26,
    // the search and the tick by ticket 830, and the two reads of the
    // catalogue in the building by ticket 825.
    // Thirty four on 2026-11-30: a patron's bill, a payment and a receipt,
    // by ticket 831. Thirty five: the desk's card read, by ticket 831.
    // Thirty six: the yearly card fee charge, by ticket 831 phase 6.
    // Forty on 2026-12-01: a title's holds queue, its place and its cancel,
    // by ticket 843, and declaring a loan lost, by ticket 844.
    // Forty one: the station reporting itself, by ticket 825.
    // Forty two: filling a hold from a copy set aside, by ticket 843.
    // Forty nine on 2026-12-02: the fetch inbox's list, counts and five
    // verbs, by ticket 825 (Q109).
    // Fifty: the To fill list, by ticket 843 phase 3.
    // Fifty one: what a declare lost would charge, by ticket 844. A read
    // only; typing a replacement stays admin only (Q254).
    // Fifty two: giving a refund on a found copy, by ticket 844 (Q187, Q233).
    // Fifty three: declaring a scanned copy's loan lost at the desk, by
    // ticket 844 (Q233).
    // Fifty four: recording a use in the building at the desk, a shelf
    // action as a return is, by ticket 914.
    // Fifty six: spending a hold code off a record and a scan under the hold
    // it gives, by ticket 825 phase 9 (Q137). Making the code is not one.
    // Fifty seven: returning a loan by its id, for the stocktake's Return it
    // now, which returns the loan the walk saw, by ticket 866.
    expect(marked().size).toBe(57);
  });

  it("exempts only operations the screen reaches and the schema still has", () => {
    const ids = new Set(
      [...reached().names].map((name) => callers().get(name)).filter(Boolean),
    );
    expect(
      Object.keys(ANSWERED_WITHOUT_A_SESSION).filter((id) => !ids.has(id)),
    ).toEqual([]);
  });
});

function renderAt(route: string, isAdmin = false) {
  return renderWithProviders(
    <StationPage
      accountId={1}
      isAdmin={isAdmin}
      label="Front desk"
      onLeave={() => {}}
    />,
    { route },
  );
}

/** The strip's links as their names, and the one marked as the page. */
function strip() {
  const links = within(
    screen.getByRole("navigation", { name: "What a scan does here" }),
  ).getAllByRole("link");
  return {
    offered: links.map((link) => link.textContent),
    current: links
      .filter((link) => link.getAttribute("aria-current") === "page")
      .map((link) => link.textContent),
  };
}

/** The header's links between scanning and the catalogue, the one marked as the page. */
function current() {
  return within(
    screen.getByRole("navigation", { name: "What this station shows" }),
  )
    .getAllByRole("link")
    .filter((link) => link.getAttribute("aria-current") === "page")
    .map((link) => link.textContent);
}

describe("what a station draws", () => {
  let api: MockApi;

  beforeEach(() => {
    installCamera();
    api = mockApi();
    api.on("/api/books/tags", { body: [] });
    api.on("/api/books/already-held", { body: { match: null, book_ids: [] } });
    api.on("/api/collections", { body: [] });
    api.on("/api/stations/report", { status: 204 }, "POST");
  });

  it("offers acquisition, the desk and stocktake, never maintenance", () => {
    renderAt("/scan");

    expect(strip()).toEqual({
      offered: ["Acquire", "Desk", "Stocktake"],
      current: ["Acquire"],
    });
  });

  it("draws a stocktake's unexpected copies with no way to file them", async () => {
    // Filing is a bulk write a station's token may not make.
    api.on("/api/stocktakes/3", {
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
          unexpected: [{ book_id: 9, title: "Piranesi", location: "Attic" }],
          unknown: [],
        },
      },
    });
    renderAt("/stocktake?id=3");

    expect(await screen.findByText("Piranesi")).toBeInTheDocument();
    expect(strip().current).toEqual(["Stocktake"]);
    expect(
      screen.queryByRole("button", { name: "File these here" }),
    ).not.toBeInTheDocument();
  });

  it("draws the desk at /desk", () => {
    renderAt("/desk");

    expect(
      screen.getByRole("heading", { name: "Circulation desk" }),
    ).toBeInTheDocument();
    expect(strip().current).toEqual(["Desk"]);
  });

  it("offers no book drop at the desk: a station never dates a return", () => {
    // Owner, Q410 of ticket 852: the borrower holds a station's scanner.
    renderAt("/desk");

    expect(
      screen.getByLabelText("Accession number or ISBN"),
    ).toBeInTheDocument();
    expect(
      screen.queryByLabelText("Book drop: date returns to an earlier day"),
    ).toBeNull();
  });

  it("offers Declare lost at the desk, though acting for no admin", () => {
    renderAt("/desk");

    expect(
      screen.getByRole("tab", { name: "Declare lost" }),
    ).toBeInTheDocument();
  });

  it("offers no lending past a loan limit, though enrolled for an admin", async () => {
    // The server refuses a station's acknowledgement whoever it acts as.
    api.on("/api/loans/desk/checkout", {
      status: 409,
      body: { detail: { message: "x", code: "loan_limit" } },
    });
    renderAt("/desk", true);
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Check out" }));
    const field = screen.getByLabelText("Accession number or ISBN");
    await user.type(field, "41234567895{Enter}");
    await user.type(field, "9780306406157{Enter}");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Ask an admin to lend past the loan limit.",
    );
    expect(screen.queryByRole("button", { name: "Lend it anyway" })).toBeNull();
  });

  it("draws the catalogue in the building at /catalogue", async () => {
    api.on(/\/api\/visit\/books/, {
      body: { items: [], total: 0, page: 1, page_size: 24 },
    });
    renderAt("/catalogue");

    expect(
      await screen.findByRole("heading", { name: "Catalogue" }),
    ).toBeInTheDocument();
    expect(current()).toEqual(["Catalogue"]);
  });

  it("marks scanning as the page in every scanning mode", () => {
    renderAt("/desk");

    expect(current()).toEqual(["Scanning"]);
  });

  it("names the scan page's mode in the URL from the start path", () => {
    const { path } = renderAt("/");

    expect(path()).toBe("/scan");
    expect(strip().current).toEqual(["Acquire"]);
  });

  it("draws the fetch inbox at /pickups in library mode", async () => {
    api.on("/api/settings/features", {
      body: {
        google_books_ready: false,
        goodreads_lookup_enabled: false,
        default_locale: "en",
        library_mode: true,
      },
    });
    api.on("/api/pickups/counts", {
      body: { to_fetch: 0, on_the_counter: 0, to_put_back: 0, to_fill: 0 },
    });
    api.on(/\/api\/pickups\?/, { body: [] });
    renderAt("/pickups");

    expect(
      await screen.findByRole("heading", { name: "Pickups" }),
    ).toBeInTheDocument();
    expect(current()).toEqual(["Pickups"]);
    expect(screen.queryByRole("link", { name: "Back to the desk" })).toBeNull();
  });

  it("offers an admin's station a USB printer search where the browser has WebUSB", () => {
    installWebUsb([]);
    renderAt("/scan", true);

    expect(
      screen.getByRole("button", { name: "Find a USB printer" }),
    ).toBeInTheDocument();
  });

  it("offers a member's station no USB printer search", () => {
    installWebUsb([]);
    renderAt("/scan");

    expect(
      screen.queryByRole("button", { name: "Find a USB printer" }),
    ).toBeNull();
  });

  it("draws no print queue at /pickups, and asks its doors nothing", async () => {
    api.on("/api/settings/features", {
      body: {
        google_books_ready: false,
        goodreads_lookup_enabled: false,
        default_locale: "en",
        library_mode: true,
      },
    });
    api.on("/api/pickups/counts", {
      body: { to_fetch: 0, on_the_counter: 0, to_put_back: 0, to_fill: 0 },
    });
    api.on(/\/api\/pickups\?/, { body: [] });
    api.on("/api/print/jobs", {
      body: [
        {
          id: 21,
          role: "pickup_slip",
          state: "due",
          queued_at: "2026-12-01T09:30:00Z",
          items: 3,
          stranded: false,
        },
      ],
    });
    renderAt("/pickups");
    await screen.findByRole("heading", { name: "Pickups" });
    await act(() => new Promise((done) => setTimeout(done, 0)));

    expect(screen.queryByRole("region", { name: "Print queue" })).toBeNull();
    expect(
      api.calls.filter((call) => call.url.includes("/api/print/")),
    ).toEqual([]);
  });

  it("offers a household station no fetch inbox", () => {
    renderAt("/scan");

    expect(
      within(
        screen.getByRole("navigation", { name: "What this station shows" }),
      ).queryByRole("link", { name: "Pickups" }),
    ).toBeNull();
  });
});
