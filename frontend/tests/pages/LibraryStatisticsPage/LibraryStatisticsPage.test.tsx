/** Tests for src/pages/LibraryStatisticsPage: the overview tiles, the period bar and the tabs. */

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import {
  Locale,
  StatisticsMetric,
  StatisticsTab,
  type StatisticsOverviewOut,
  type StatisticsStocktakesOut,
  type StatisticsWalkOut,
  type StatisticsTileOut,
} from "../../../src/api/generated/model";
import { createQueryClient } from "../../../src/api/query-client";
import LibraryStatisticsPage from "../../../src/pages/LibraryStatisticsPage";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

const OVERVIEW = "/api/statistics/overview";
const CATALOGUE = "/api/statistics/tabs/catalogue";
const STOCKTAKE = "/api/statistics/tabs/stocktake";
const WALKS = "/api/statistics/stocktakes";
/** The stocktake tab, named for the losses it also carries. */
const LOSSES_TAB = { name: "Losses and stocktake" };

let api: MockApi;

function tile(
  metric: StatisticsMetric,
  value: number,
  rest: Partial<StatisticsTileOut> = {},
): StatisticsTileOut {
  return {
    metric,
    reading: { value, complete: true, hidden: false, parts: [] },
    compared: null,
    ...rest,
  };
}

function overview(
  tiles: StatisticsTileOut[],
  tabs: StatisticsTab[] = [],
): StatisticsOverviewOut {
  return {
    period: { start: "2026-11-01", last: "2026-11-30" },
    comparison: { start: "2026-10-01", last: "2026-10-31" },
    tabs,
    tiles,
    currency: "EUR",
    currency_exponent: 2,
  };
}

/** The query string of the last overview request. */
function lastQuery(): URLSearchParams {
  const url = api.lastCall(OVERVIEW)?.url ?? "";
  return new URLSearchParams(url.split("?")[1] ?? "");
}

beforeEach(() => {
  api = mockApi();
  api.on(OVERVIEW, {
    body: overview([tile(StatisticsMetric.copies_held, 1234)]),
  });
});

describe("LibraryStatisticsPage", () => {
  it("shows each tile the server sends, by name and figure", async () => {
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Copies held")).toBeInTheDocument();
    expect(screen.getByText("1,234")).toBeInTheDocument();
  });

  it("draws no tile the server did not send", async () => {
    renderWithProviders(<LibraryStatisticsPage />);
    await screen.findByText("Copies held");
    expect(screen.queryByText("Valid library cards")).toBeNull();
  });

  it("asks for this month against the month before when it opens", async () => {
    renderWithProviders(<LibraryStatisticsPage />);
    await screen.findByText("Copies held");
    expect(lastQuery().get("period")).toBe("month");
    expect(lastQuery().get("comparison")).toBe("previous");
    expect(lastQuery().has("on")).toBe(false);
  });

  it("states the change against the comparison", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.issues, 12, {
          compared: { value: 10, complete: true, hidden: false, parts: [] },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(
      await screen.findByText("+2 (+20%) against the comparison"),
    ).toBeInTheDocument();
  });

  it("marks a figure whose comparison may be short", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.issues, 12, {
          compared: { value: 10, complete: false, hidden: false, parts: [] },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText(/^May be short/)).toBeInTheDocument();
  });

  it("names each overdue band", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.overdue_now, 3, {
          reading: {
            value: 3,
            complete: true,
            hidden: false,
            parts: [
              { key: "1_7", value: 2, hidden: false },
              { key: "over_90", value: 1, hidden: false },
            ],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Up to 7 days late")).toBeInTheDocument();
    expect(screen.getByText("Over 90 days late")).toBeInTheDocument();
  });

  it("steps back to the period holding the day before the one shown", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await screen.findByText("Copies held");
    await user.click(screen.getByRole("button", { name: "Earlier" }));
    await waitFor(() => expect(lastQuery().get("on")).toBe("2026-10-31"));
  });

  it("asks for the year when the year is chosen", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await screen.findByText("Copies held");
    await user.click(screen.getByRole("button", { name: "Year" }));
    await waitFor(() => expect(lastQuery().get("period")).toBe("year"));
  });

  it("asks nothing for a custom period until both days are in", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await screen.findByText("Copies held");
    const asked = api.calls.length;
    await user.click(screen.getByRole("button", { name: "Custom" }));
    expect(
      screen.getByText("Choose a first and a last day."),
    ).toBeInTheDocument();
    expect(api.calls.length).toBe(asked);
  });

  it("reports a failure instead of a blank page", async () => {
    api.on(OVERVIEW, { status: 500, body: { detail: "Broken" } });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});

function walk(rest: Partial<StatisticsWalkOut> = {}): StatisticsWalkOut {
  return {
    location: "Shelf A",
    started_at: "2026-11-02T09:00:00Z",
    closed_at: "2026-11-03T17:00:00Z",
    expected: 40,
    seen: 38,
    missing: 2,
    misplaced: 1,
    unknown: 0,
    sightings: 39,
    by_search: 3,
    ...rest,
  };
}

function walks(
  rest: Partial<StatisticsStocktakesOut> = {},
): StatisticsStocktakesOut {
  return {
    period: { start: "2026-11-01", last: "2026-11-30" },
    walks: [walk()],
    unchecked: [],
    ...rest,
  };
}

describe("LibraryStatisticsPage tabs", () => {
  beforeEach(() => {
    api.on(OVERVIEW, {
      body: overview(
        [tile(StatisticsMetric.copies_held, 1234)],
        [StatisticsTab.catalogue, StatisticsTab.stocktake],
      ),
    });
    api.on(CATALOGUE, {
      body: overview([tile(StatisticsMetric.missing_fields, 7)]),
    });
    api.on(STOCKTAKE, {
      body: overview([tile(StatisticsMetric.stocktakes, 1)]),
    });
    api.on(WALKS, { body: walks() });
  });

  it("offers the overview and each tab the server names", async () => {
    renderWithProviders(<LibraryStatisticsPage />);
    expect(
      await screen.findByRole("tab", { name: "Catalogue" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Overview" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("tab", LOSSES_TAB)).toBeInTheDocument();
  });

  it("offers no tab the server did not name", async () => {
    renderWithProviders(<LibraryStatisticsPage />);
    await screen.findByRole("tab", { name: "Catalogue" });
    expect(screen.queryByRole("tab", { name: "System" })).toBeNull();
  });

  it("asks for no tab's tiles until that tab opens", async () => {
    renderWithProviders(<LibraryStatisticsPage />);
    await screen.findByText("Copies held");
    expect(api.lastCall(CATALOGUE)).toBeUndefined();
    expect(api.lastCall(WALKS)).toBeUndefined();
  });

  it("shows an opened tab's tiles in place of the overview's", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await user.click(await screen.findByRole("tab", { name: "Catalogue" }));
    expect(
      await screen.findByText("Titles missing a field"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Copies held")).toBeNull();
  });

  it("lists each stocktake closed in the period on the stocktake tab", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await user.click(await screen.findByRole("tab", LOSSES_TAB));
    const table = await screen.findByRole("table", {
      name: "Stocktakes closed in the period",
    });
    expect(table).toHaveTextContent("Shelf A");
    expect(table).toHaveTextContent("38");
  });

  it("names the collection a walk with no location checked", async () => {
    api.on(WALKS, {
      body: walks({
        walks: [
          walk({ location: null, collection: "Reserve" }),
          walk({ location: null, collection: null }),
        ],
      }),
    });
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await user.click(await screen.findByRole("tab", LOSSES_TAB));
    const rows = within(
      await screen.findByRole("table", {
        name: "Stocktakes closed in the period",
      }),
    ).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("Reserve (collection)");
    expect(rows[2]).toHaveTextContent("Collection (no longer shown)");
  });

  it("says a count was not kept by a report closed before it was", async () => {
    api.on(WALKS, {
      body: walks({ walks: [walk({ expected: null, seen: null })] }),
    });
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await user.click(await screen.findByRole("tab", LOSSES_TAB));
    expect(await screen.findAllByText("Not kept")).toHaveLength(2);
  });

  it("asks for the missing day on the stocktake tab and draws no table or failure", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await user.click(await screen.findByRole("tab", LOSSES_TAB));
    await screen.findByRole("table", {
      name: "Stocktakes closed in the period",
    });
    await user.click(screen.getByRole("button", { name: "Custom" }));
    expect(
      screen.getByText("Choose a first and a last day."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("lists a location no stocktake ever checked", async () => {
    api.on(WALKS, {
      body: walks({ unchecked: [{ location: "Cellar", last_closed: null }] }),
    });
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await user.click(await screen.findByRole("tab", LOSSES_TAB));
    expect(
      await screen.findByText("Cellar: Never checked"),
    ).toBeInTheDocument();
  });

  it("names the tabs in German", async () => {
    renderWithProviders(<LibraryStatisticsPage />, { locale: "de" });
    expect(
      await screen.findByRole("tab", { name: "Verluste und Inventur" }),
    ).toBeInTheDocument();
  });
});

describe("LibraryStatisticsPage figures that are not counts", () => {
  it("writes the storage in use in bytes", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.storage, 1_500_000, {
          reading: {
            value: 1_500_000,
            complete: true,
            hidden: false,
            parts: [{ key: "database", value: 1_000_000, hidden: false }],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("1.5 MB")).toBeInTheDocument();
    expect(screen.getByText("1 MB")).toBeInTheDocument();
  });

  it("writes the oldest loan kept in days", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.retention, 4, {
          reading: {
            value: 4,
            complete: true,
            hidden: false,
            parts: [{ key: "oldest_returned_days", value: 400, hidden: false }],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("400 days")).toBeInTheDocument();
  });

  it("blames a short stocktake figure on a report closed earlier", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.missing_at_stocktake, 2, {
          reading: { value: 2, complete: false, hidden: false, parts: [] },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(
      await screen.findByText(/a stocktake was closed before/),
    ).toBeInTheDocument();
  });
});

/** A reading of three, all of it in the one band `key`. */
function banded(key: string) {
  return {
    value: 3,
    complete: true,
    hidden: false,
    parts: [{ key, value: 3, hidden: false }],
  };
}

describe("LibraryStatisticsPage collection and circulation figures", () => {
  it("writes turnover from hundredths, its parts as plain counts", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.turnover, 125, {
          reading: {
            value: 125,
            complete: true,
            hidden: false,
            parts: [
              { key: "issues", value: 50, hidden: false },
              { key: "copies", value: 40, hidden: false },
            ],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("1.25")).toBeInTheDocument();
    expect(screen.getByText("50")).toBeInTheDocument();
    expect(screen.getByText("40")).toBeInTheDocument();
  });

  it("names each band of copies per title and of loans per copy", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.copies_per_title, 3, {
          reading: banded("copies_1"),
        }),
        tile(StatisticsMetric.loans_per_copy, 3, {
          reading: banded("loans_1"),
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("One copy")).toBeInTheDocument();
    expect(screen.getByText("Once")).toBeInTheDocument();
  });

  it("names a copy's condition where none was recorded", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.condition, 2, {
          reading: {
            value: 2,
            complete: true,
            hidden: false,
            parts: [{ key: "unknown", value: 2, hidden: false }],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Not recorded")).toBeInTheDocument();
  });

  it("names a renewal refused because the loan was for the reading room", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.renewals_refused, 3, {
          reading: banded("reading_room"),
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Reading room loan")).toBeInTheDocument();
  });

  it("names a renewal refused before the loan rule's wait ended", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.renewals_refused, 3, {
          reading: banded("too_soon"),
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Too early to renew")).toBeInTheDocument();
  });

  it("draws the collection table and the weeding list on the collection tab", async () => {
    api.on(OVERVIEW, {
      body: overview(
        [tile(StatisticsMetric.copies_held, 1)],
        [StatisticsTab.collection],
      ),
    });
    api.on("/api/statistics/tabs/collection", {
      body: overview([tile(StatisticsMetric.stock_by_format, 1)]),
    });
    api.on("/api/statistics/collections", {
      body: {
        period: { start: "2026-11-01", last: "2026-11-30" },
        complete: true,
        hidden: false,
        idle_months: 24,
        collections: [],
      },
    });
    api.on("/api/statistics/weeding", {
      body: { months: 24, total: 0, copies: [] },
    });
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await user.click(await screen.findByRole("tab", { name: "Collection" }));
    expect(await screen.findByText("Use by collection")).toBeInTheDocument();
    expect(await screen.findByText("Weeding list")).toBeInTheDocument();
  });

  it("draws the most lent copies on the circulation tab", async () => {
    api.on(OVERVIEW, {
      body: overview(
        [tile(StatisticsMetric.copies_held, 1)],
        [StatisticsTab.circulation],
      ),
    });
    api.on("/api/statistics/tabs/circulation", {
      body: overview([tile(StatisticsMetric.renewals, 1)]),
    });
    api.on("/api/statistics/most-lent", {
      body: {
        period: { start: "2026-11-01", last: "2026-11-30" },
        complete: true,
        hidden: false,
        copies: [{ book_id: 1, title: "Popular", loans: 9 }],
      },
    });
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await user.click(await screen.findByRole("tab", { name: "Circulation" }));
    expect(await screen.findByText("Popular")).toBeInTheDocument();
  });
});

/** A part as the server sends it, shown unless `hidden`. */
function part(key: string, value: number, hidden = false) {
  return { key, value, hidden };
}

function lookups() {
  return overview([
    tile(StatisticsMetric.lookups, 5, {
      reading: {
        value: 5,
        complete: true,
        hidden: false,
        parts: [
          part("dnb", 5),
          part("dnb.found", 3),
          part("dnb.failed", 1),
          part("example.org.found", 2),
        ],
      },
    }),
  ]);
}

describe("LibraryStatisticsPage patron and request figures", () => {
  it("writes a hidden part as hidden and draws it no bar", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.fee_exempt, 0, {
          reading: {
            value: 0,
            complete: true,
            hidden: true,
            parts: [part("exempt", 0, true), part("liable", 0, true)],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    const shown = await screen.findAllByText("hidden");
    expect(shown).toHaveLength(3);
    for (const name of ["Exempt from fees", "Paying fees"]) {
      const row = screen.getByText(name).closest("li");
      expect(row?.querySelector("svg")).toBeNull();
    }
  });

  it("states no change against a hidden comparison", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.active_borrowers, 12, {
          compared: { value: 0, complete: true, hidden: true, parts: [] },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("12")).toBeInTheDocument();
    expect(screen.queryByText(/against the comparison/)).toBeNull();
  });

  it("writes a hidden figure in German", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.erasures, 0, {
          reading: { value: 0, complete: true, hidden: true, parts: [] },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />, { locale: "de" });
    expect(await screen.findByText("verborgen")).toBeInTheDocument();
  });

  it("shows a renewed count under five as it is, with no bar", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.cards_lapsed, 9, {
          reading: {
            value: 9,
            complete: true,
            hidden: false,
            parts: [part("renewed", 2)],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    const row = (await screen.findByText("Cards renewed")).closest("li");
    expect(row).toHaveTextContent("2");
    expect(row?.querySelector("svg")).toBeNull();
  });

  it("names a category as the library spelled it, even one a shared part shares", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.cards_by_category, 12, {
          reading: {
            value: 12,
            complete: true,
            hidden: false,
            parts: [part("unknown", 6), part("", 6)],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("unknown")).toBeInTheDocument();
    expect(screen.getByText("In no category")).toBeInTheDocument();
    expect(screen.queryByText("Unknown")).toBeNull();
  });

  it("names the merged hidden areas as other groups, never by their key", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.catchment, 16, {
          reading: {
            value: 16,
            complete: true,
            hidden: false,
            parts: [part("101", 9), part(" ", 0, true)],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    const row = (await screen.findByText("Other groups")).closest("li");
    expect(row).toHaveTextContent("hidden");
    expect(row?.querySelector("svg")).toBeNull();
  });

  it("draws a kept search term as it was typed, even one a shared part names", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.empty_searches, 7, {
          reading: {
            value: 7,
            complete: true,
            hidden: false,
            parts: [part("isbn", 3)],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("isbn")).toBeInTheDocument();
    expect(screen.queryByText("No ISBN")).toBeNull();
  });

  it("names each catalogue asked and what it found and failed at", async () => {
    api.on(OVERVIEW, { body: lookups() });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(
      await screen.findByText("German National Library"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Found by German National Library"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("German National Library did not answer"),
    ).toBeInTheDocument();
    expect(screen.getByText("Found by example.org")).toBeInTheDocument();
  });

  it("names the lookup parts in German", async () => {
    api.on(OVERVIEW, { body: lookups() });
    renderWithProviders(<LibraryStatisticsPage />, { locale: "de" });
    expect(
      await screen.findByText("Gefunden bei Deutsche Nationalbibliothek"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Deutsche Nationalbibliothek hat nicht geantwortet"),
    ).toBeInTheDocument();
  });

  it("names the records opened beside the catalogue searches", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.catalogue_searches, 4, {
          reading: {
            value: 4,
            complete: true,
            hidden: false,
            parts: [part("record_views", 9)],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Catalogue searches")).toBeInTheDocument();
    expect(screen.getByText("Records opened")).toBeInTheDocument();
  });

  it.each([
    StatisticsMetric.cards_by_category,
    StatisticsMetric.catchment,
    StatisticsMetric.self_service,
    StatisticsMetric.reachable,
    StatisticsMetric.fee_exempt,
  ])("writes a hidden part of %s as hidden", async (metric) => {
    api.on(OVERVIEW, {
      body: overview([
        tile(metric, 9, {
          reading: {
            value: 9,
            complete: true,
            hidden: false,
            parts: [part("shown", 9), part(" ", 0, true)],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("hidden")).toBeInTheDocument();
  });

  it("writes the mean wait for a decision in minutes", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.approval_requests, 7, {
          reading: {
            value: 7,
            complete: true,
            hidden: false,
            parts: [part("approved", 6), part("decision_minutes", 95)],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("95 minutes")).toBeInTheDocument();
    expect(screen.getByText("Approved")).toBeInTheDocument();
  });

  it("names the requests tab", async () => {
    api.on(OVERVIEW, {
      body: overview(
        [tile(StatisticsMetric.copies_held, 1)],
        [StatisticsTab.requests],
      ),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(
      await screen.findByRole("tab", { name: "Requests" }),
    ).toBeInTheDocument();
  });
});

/** Opens the money tab and waits for its first tile. */
async function openMoney() {
  const user = userEvent.setup();
  renderWithProviders(<LibraryStatisticsPage />);
  await user.click(await screen.findByRole("tab", { name: "Money" }));
  await screen.findByText("Fees settled");
}

describe("LibraryStatisticsPage, the money tab", () => {
  const MONEY = "/api/statistics/tabs/money";

  beforeEach(() => {
    api.on(OVERVIEW, {
      body: overview(
        [tile(StatisticsMetric.copies_held, 1)],
        [StatisticsTab.money],
      ),
    });
    api.on(MONEY, {
      body: overview([
        tile(StatisticsMetric.fees_settled, 250, {
          reading: {
            value: 250,
            complete: true,
            hidden: false,
            parts: [
              { key: "cash", value: 550, hidden: false },
              { key: "voided", value: -300, hidden: false },
            ],
          },
          compared: { value: 100, complete: true, hidden: false, parts: [] },
        }),
        tile(StatisticsMetric.fee_collection_rate, 45, {
          compared: { value: 40, complete: true, hidden: false, parts: [] },
        }),
      ]),
    });
  });

  it("writes a money figure in the library's currency", async () => {
    await openMoney();
    expect(screen.getByText("EUR 2.50")).toBeInTheDocument();
  });

  it("writes the change of a money figure in the currency", async () => {
    await openMoney();
    expect(screen.getByText(/\+EUR\s1\.50 \(\+150%\)/)).toBeInTheDocument();
  });

  it("writes a void as a negative line", async () => {
    await openMoney();
    expect(screen.getByText("Voided")).toBeInTheDocument();
    expect(screen.getByText("-EUR 3.00")).toBeInTheDocument();
  });

  it("writes the collection rate as a percent", async () => {
    await openMoney();
    expect(screen.getByText("45%")).toBeInTheDocument();
  });

  it("writes the change of the collection rate in percentage points", async () => {
    await openMoney();
    expect(
      screen.getByText("+5 percentage points against the comparison"),
    ).toBeInTheDocument();
  });

  it("leads to the cash up", async () => {
    await openMoney();
    expect(screen.getByRole("link", { name: "Cash up a day" })).toHaveAttribute(
      "href",
      "/statistics/cash-up",
    );
  });

  describe("the hours tab", () => {
    beforeEach(() => {
      api.on(OVERVIEW, {
        body: overview(
          [tile(StatisticsMetric.visits, 47)],
          [StatisticsTab.hours],
        ),
      });
      api.on("/api/statistics/tabs/hours", {
        body: overview([tile(StatisticsMetric.scheduled_hours, 900)]),
      });
      api.on("/api/statistics/busy-times", {
        body: {
          period: { start: "2026-11-01", last: "2026-11-30" },
          complete: true,
          cells: [],
          week: [],
        },
      });
      api.on("/api/statistics/visits", {
        body: { year: 2026, months: [], days: [] },
      });
    });

    it("writes the hours scheduled in hours, beside the busy times", async () => {
      const user = userEvent.setup();
      renderWithProviders(<LibraryStatisticsPage />);
      await user.click(
        await screen.findByRole("tab", { name: "Hours and visits" }),
      );
      expect(await screen.findByText("15 hours")).toBeInTheDocument();
      expect(
        await screen.findByText("Busy times at the desk", { selector: "h2" }),
      ).toBeInTheDocument();
    });

    it("draws the visits entry for an admin", async () => {
      const user = userEvent.setup();
      renderWithProviders(<LibraryStatisticsPage isAdmin />);
      await user.click(
        await screen.findByRole("tab", { name: "Hours and visits" }),
      );
      expect(await screen.findByText("Visits entered")).toBeInTheDocument();
    });

    it("draws no visits entry for a member", async () => {
      const user = userEvent.setup();
      renderWithProviders(<LibraryStatisticsPage />);
      await user.click(
        await screen.findByRole("tab", { name: "Hours and visits" }),
      );
      await screen.findByText("Busy times at the desk", { selector: "h2" });
      expect(screen.queryByText("Visits entered")).toBeNull();
      expect(api.lastCall("/api/statistics/visits")).toBeUndefined();
    });

    it("offers an admin the door counter, without asking for it until opened", async () => {
      const user = userEvent.setup();
      renderWithProviders(<LibraryStatisticsPage isAdmin />);
      await user.click(
        await screen.findByRole("tab", { name: "Hours and visits" }),
      );
      expect(
        await screen.findByRole("button", { name: "Set up a door counter" }),
      ).toBeInTheDocument();
      expect(api.lastCall("/api/statistics/visits/counter")).toBeUndefined();
    });

    it("offers a member no door counter", async () => {
      const user = userEvent.setup();
      renderWithProviders(<LibraryStatisticsPage />);
      await user.click(
        await screen.findByRole("tab", { name: "Hours and visits" }),
      );
      await screen.findByText("Busy times at the desk", { selector: "h2" });
      expect(screen.queryByText("Door counter")).toBeNull();
    });

    it("names the tab in German", async () => {
      renderWithProviders(<LibraryStatisticsPage />, { locale: Locale.de });
      expect(
        await screen.findByRole("tab", { name: "Öffnungszeiten und Besuche" }),
      ).toBeInTheDocument();
    });
  });
});

describe("LibraryStatisticsPage, the tab strip by keyboard", () => {
  beforeEach(() => {
    api.on(OVERVIEW, {
      body: overview(
        [tile(StatisticsMetric.copies_held, 1)],
        [StatisticsTab.catalogue, StatisticsTab.stocktake],
      ),
    });
    api.on(CATALOGUE, {
      body: overview([tile(StatisticsMetric.missing_fields, 7)]),
    });
    api.on(STOCKTAKE, {
      body: overview([tile(StatisticsMetric.stocktakes, 1)]),
    });
    api.on(WALKS, { body: walks() });
  });

  it("puts only the selected tab in the tab order", async () => {
    renderWithProviders(<LibraryStatisticsPage />);
    const catalogue = await screen.findByRole("tab", { name: "Catalogue" });
    expect(catalogue).toHaveAttribute("tabindex", "-1");
    expect(screen.getByRole("tab", { name: "Overview" })).toHaveAttribute(
      "tabindex",
      "0",
    );
  });

  it("selects and focuses the next tab on the right arrow", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await screen.findByRole("tab", { name: "Catalogue" });
    screen.getByRole("tab", { name: "Overview" }).focus();
    await user.keyboard("{ArrowRight}");
    const catalogue = screen.getByRole("tab", { name: "Catalogue" });
    expect(catalogue).toHaveAttribute("aria-selected", "true");
    expect(catalogue).toHaveFocus();
  });

  it("wraps from the first tab to the last on the left arrow", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await screen.findByRole("tab", { name: "Catalogue" });
    screen.getByRole("tab", { name: "Overview" }).focus();
    await user.keyboard("{ArrowLeft}");
    expect(screen.getByRole("tab", LOSSES_TAB)).toHaveFocus();
  });

  it("selects the last tab on End and the first on Home", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await screen.findByRole("tab", { name: "Catalogue" });
    screen.getByRole("tab", { name: "Overview" }).focus();
    await user.keyboard("{End}");
    expect(screen.getByRole("tab", LOSSES_TAB)).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await user.keyboard("{Home}");
    expect(screen.getByRole("tab", { name: "Overview" })).toHaveFocus();
  });

  it("names the panel after the tab that controls it", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    const catalogue = await screen.findByRole("tab", { name: "Catalogue" });
    await user.click(catalogue);
    const panel = screen.getByRole("tabpanel", { name: "Catalogue" });
    expect(catalogue).toHaveAttribute("aria-controls", panel.id);
    expect(
      await within(panel).findByText("Titles missing a field"),
    ).toBeInTheDocument();
  });
});

describe("LibraryStatisticsPage, the catalogue figures of A7", () => {
  it("names the authors no identifier names beside the headings", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.authority_work, 2, {
          reading: {
            value: 2,
            complete: true,
            hidden: false,
            parts: [part("authors", 9), part("unidentified_authors", 4)],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(
      await screen.findByText("Authors without an identifier"),
    ).toBeInTheDocument();
  });

  it("says the duplicates figure counts groups", async () => {
    api.on(OVERVIEW, {
      body: overview([tile(StatisticsMetric.duplicates, 3)]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(
      await screen.findByText("Groups of possible duplicates"),
    ).toBeInTheDocument();
  });

  it("names each catalogue records were kept from", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.catalogue_records, 5, {
          reading: {
            value: 5,
            complete: true,
            hidden: false,
            parts: [part("dnb", 5)],
          },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(
      await screen.findByText("Records kept from a catalogue"),
    ).toBeInTheDocument();
    expect(screen.getByText("German National Library")).toBeInTheDocument();
  });
});

/** Render the page and open its system tab. */
async function openSystem(locale?: "de") {
  const user = userEvent.setup();
  renderWithProviders(<LibraryStatisticsPage />, { locale: locale ?? "en" });
  await user.click(await screen.findByRole("tab", { name: "System" }));
}

describe("LibraryStatisticsPage, the system tab", () => {
  const SYSTEM = "/api/statistics/system";

  beforeEach(() => {
    api.on(OVERVIEW, {
      body: overview(
        [tile(StatisticsMetric.copies_held, 1)],
        [StatisticsTab.system],
      ),
    });
    api.on("/api/statistics/tabs/system", {
      body: overview([tile(StatisticsMetric.storage, 10)]),
    });
    api.on(SYSTEM, {
      body: {
        schema_head: "e920a3c5d7f1",
        archived_at: "2026-11-20T03:00:00Z",
        archive_bytes: 1_500_000,
        restored_at: null,
      },
    });
  });

  it("shows the schema head and the last backup's size", async () => {
    await openSystem();
    expect(await screen.findByText("e920a3c5d7f1")).toBeInTheDocument();
    expect(screen.getByText("1.5 MB")).toBeInTheDocument();
  });

  it("says a library never restored was never restored", async () => {
    await openSystem();
    const restored = await screen.findByText("Last restore");
    expect(restored.nextElementSibling).toHaveTextContent("Never");
  });

  it("asks for the system facts only once the tab opens", async () => {
    renderWithProviders(<LibraryStatisticsPage />);
    await screen.findByRole("tab", { name: "System" });
    expect(api.lastCall(SYSTEM)).toBeUndefined();
  });

  it("asks for the system facts again each time the tab opens", async () => {
    const user = userEvent.setup();
    // The app's own client: the test client is never stale, so it could not
    // tell this from the app's half minute default.
    renderWithProviders(<LibraryStatisticsPage />, {
      queryClient: createQueryClient(),
    });
    await user.click(await screen.findByRole("tab", { name: "System" }));
    await screen.findByText("e920a3c5d7f1");
    await user.click(screen.getByRole("tab", { name: "Overview" }));
    api.on(SYSTEM, {
      body: {
        schema_head: "e920a3c5d7f1",
        archived_at: "2026-11-21T03:00:00Z",
        archive_bytes: 2_500_000,
        restored_at: null,
      },
    });
    await user.click(screen.getByRole("tab", { name: "System" }));
    expect(await screen.findByText("2.5 MB")).toBeInTheDocument();
  });

  it("writes the system facts in German", async () => {
    await openSystem("de");
    const restored = await screen.findByText("Letzte Wiederherstellung");
    expect(restored.nextElementSibling).toHaveTextContent("Nie");
  });
});

/** A tile whose reading carries these parts. */
function withParts(
  metric: StatisticsMetric,
  value: number,
  parts: ReturnType<typeof part>[],
): StatisticsTileOut {
  return tile(metric, value, {
    reading: { value, complete: true, hidden: false, parts },
  });
}

describe("LibraryStatisticsPage pickup and hold figures", () => {
  it("writes the pickup times in minutes and their counts as counts", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.pickup_times, 25, [
          part("ready", 2),
          part("collect_minutes", 90),
          part("collected_from_counter", 3),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("25 minutes")).toBeInTheDocument();
    expect(screen.getByText("90 minutes")).toBeInTheDocument();
    expect(screen.getByText("Collected from the counter")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
  });

  it("writes a hold's mean wait in days beside how the holds ended", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.holds, 5, [
          part("filled", 2),
          part("cancelled", 1),
          part("wait_days", 4),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("4 days")).toBeInTheDocument();
    expect(screen.getByText("Filled")).toBeInTheDocument();
    expect(screen.getByText("Cancelled")).toBeInTheDocument();
  });

  it("writes the holds per copy from hundredths, its parts as plain counts", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.demand_pressure, 150, [
          part("waiting", 3),
          part("copies", 2),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("1.50")).toBeInTheDocument();
    expect(screen.getByText("Holds waiting")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
  });

  it("names the door each copy put aside came through", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.pickups_filed, 3, [
          part("hold", 1),
          part("patron", 2),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Filling a hold")).toBeInTheDocument();
    expect(screen.getByText("Asked by the patron")).toBeInTheDocument();
  });

  it("names the door of a request refused at the limit in German", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.request_limit_hits, 2, [part("lectern", 2)]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />, { locale: "de" });
    expect(await screen.findByText("Am Lesepult")).toBeInTheDocument();
  });

  it("draws the queues on the requests tab", async () => {
    api.on(OVERVIEW, {
      body: overview(
        [tile(StatisticsMetric.copies_held, 1)],
        [StatisticsTab.requests],
      ),
    });
    api.on("/api/statistics/tabs/requests", {
      body: overview([tile(StatisticsMetric.holds, 1)]),
    });
    api.on("/api/statistics/queues", {
      body: {
        total: 1,
        buy_ratio: 3,
        titles: [
          {
            instance_id: 1,
            title: "Wanted",
            waiting: 4,
            copies: 1,
            buy_signal: true,
          },
        ],
      },
    });
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await user.click(await screen.findByRole("tab", { name: "Requests" }));
    expect(await screen.findByText("Wanted")).toBeInTheDocument();
  });
});

describe("LibraryStatisticsPage loss figures", () => {
  it("names how each copy went lost", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.lost, 3, [
          part("automatic", 1),
          part("declared", 1),
          part("not_on_loan", 1),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Copies lost")).toBeInTheDocument();
    expect(screen.getByText("Declared lost automatically")).toBeInTheDocument();
    expect(screen.getByText("Declared lost by staff")).toBeInTheDocument();
    expect(screen.getByText("Marked lost off loan")).toBeInTheDocument();
  });

  it("names how each claim ended in German", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.claims, 3, [
          part("returned", 1),
          part("lost", 1),
          part("withdrawn", 0),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />, { locale: "de" });
    expect(
      await screen.findByText("Als zurückgegeben gemeldet"),
    ).toBeInTheDocument();
    expect(screen.getByText("Als verloren erklärt")).toBeInTheDocument();
    expect(screen.getByText("Meldung zurückgenommen")).toBeInTheDocument();
  });

  it("writes the replacement recovered in the currency, a refund as a negative line", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.replacement_recovered, 500, [
          part("charged", 800),
          part("paid", 800),
          part("refunded", -300),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("EUR 5.00")).toBeInTheDocument();
    expect(screen.getByText("Refunded")).toBeInTheDocument();
    expect(screen.getByText("-EUR 3.00")).toBeInTheDocument();
  });
});

describe("LibraryStatisticsPage doors and stations", () => {
  it("names each door a loan event came through", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.loans_by_door, 6, [
          part("desk", 1),
          part("station", 1),
          part("book_page", 1),
          part("self_service", 1),
          part("stocktake", 1),
          part("approval", 1),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Loans by door")).toBeInTheDocument();
    for (const name of [
      "At the desk",
      "At a station",
      "On the copy's page",
      "Self service",
      "Found at a stocktake",
      "Approved request",
    ]) {
      expect(screen.getByText(name)).toBeInTheDocument();
    }
  });

  it("names a station by its label, even one a shared part shares, and a removed one as removed", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.station_transactions, 5, [
          part("Front hall", 3),
          part("unknown", 1),
          part("", 1),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Front hall")).toBeInTheDocument();
    expect(screen.getByText("unknown")).toBeInTheDocument();
    expect(screen.getByText("A removed station")).toBeInTheDocument();
    expect(screen.queryByText("Unknown")).toBeNull();
  });

  it("names the desk load's doors in German", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.load_by_door, 2, [
          part("self_service", 1),
          part("stocktake", 1),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />, { locale: "de" });
    expect(await screen.findByText("Selbstbedienung")).toBeInTheDocument();
    expect(screen.getByText("Bei einer Inventur gefunden")).toBeInTheDocument();
  });
});

describe("LibraryStatisticsPage in house use", () => {
  it("names the three figures of use in the building", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.reading_room_loans, 1),
        tile(StatisticsMetric.uses_here, 2),
        tile(StatisticsMetric.use_with_in_house, 3),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Reading room loans")).toBeInTheDocument();
    expect(screen.getByText("Uses in the building")).toBeInTheDocument();
    expect(
      screen.getByText("Use including in the building"),
    ).toBeInTheDocument();
  });

  it("names the uses in the building among every use, in German too", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.use_with_in_house, 6, [
          part("issues", 3),
          part("renewals", 1),
          part("used_here", 2),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />, { locale: "de" });
    expect(await screen.findByText("Nutzungen im Haus")).toBeInTheDocument();
  });
});

describe("LibraryStatisticsPage digital lending figures", () => {
  it("offers the digital tab by its name", async () => {
    api.on(OVERVIEW, {
      body: overview(
        [tile(StatisticsMetric.copies_held, 1)],
        [StatisticsTab.digital],
      ),
    });
    renderWithProviders(<LibraryStatisticsPage />, { locale: "de" });
    expect(
      await screen.findByRole("tab", { name: "Digitale Ausleihe" }),
    ).toBeInTheDocument();
  });

  it("writes the loans ended early beside the file loans, with no bar", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.file_loans, 5, [
          part("given_back", 2),
          part("ran_out", 1),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("File loans")).toBeInTheDocument();
    const row = screen.getByText("Ended early").closest("li");
    expect(row).toHaveTextContent("2");
    expect(row?.querySelector("svg")).toBeNull();
    expect(screen.getByText("Ran out")).toBeInTheDocument();
  });

  it("names each rights basis a file is held on in German", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.files_held, 3, [
          part("public_domain", 2),
          part("licensed", 1),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />, { locale: "de" });
    expect(await screen.findByText("Gemeinfrei")).toBeInTheDocument();
    expect(screen.getByText("Lizenziert")).toBeInTheDocument();
  });

  it("names how each LCP licence closed, not as an unknown part", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.lcp_licences, 4, [
          part("revoked_by_endpaper", 1),
          part("unknown", 1),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Revoked by Endpaper")).toBeInTheDocument();
    expect(
      screen.getByText("No longer held by the server"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Unknown")).toBeNull();
  });

  it("draws the files with every place taken on the digital tab", async () => {
    api.on(OVERVIEW, {
      body: overview(
        [tile(StatisticsMetric.copies_held, 1)],
        [StatisticsTab.digital],
      ),
    });
    api.on("/api/statistics/tabs/digital", {
      body: overview([tile(StatisticsMetric.file_saturation, 1)]),
    });
    api.on("/api/statistics/file-saturation", {
      body: {
        period: { start: "2026-11-01", last: "2026-11-30" },
        complete: true,
        days: 30,
        total: 1,
        files: [{ book_id: 1, title: "Much wanted", copies: 1, full_days: 3 }],
      },
    });
    const user = userEvent.setup();
    renderWithProviders(<LibraryStatisticsPage />);
    await user.click(
      await screen.findByRole("tab", { name: "Digital lending" }),
    );
    expect(await screen.findByText("Much wanted")).toBeInTheDocument();
  });

  it("names each feed document a reader app asked for", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.reader_app_use, 3, [
          part("start", 1),
          part("lendable", 2),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Start page")).toBeInTheDocument();
    expect(screen.getByText("Lendable files")).toBeInTheDocument();
  });
});

describe("LibraryStatisticsPage device and print figures", () => {
  it("names the print jobs by role, written as counts beside the mean wait in minutes", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.print_volume, 4, [
          part("pickup_slip", 3),
          part("spine_label", 1),
          part("by_hand", 2),
          part("lapsed", 1),
          part("wait_minutes", 12),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Print jobs sent")).toBeInTheDocument();
    expect(screen.getByText("Pickup slips").closest("li")).toHaveTextContent(
      "3",
    );
    const byHand = screen.getByText("Sent by hand").closest("li");
    expect(byHand).toHaveTextContent("2");
    expect(byHand?.querySelector("svg")).toBeNull();
    expect(
      screen.getByText("Mean wait in the queue").closest("li"),
    ).toHaveTextContent("12 minutes");
  });

  it("writes each device's time online as a percent, by its label even where a shared part is spelled so", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.device_uptime, 70, [
          part("Front hall", 90),
          part("revoked", 50),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(await screen.findByText("Devices online")).toBeInTheDocument();
    expect(screen.getByText("Front hall").closest("li")).toHaveTextContent(
      "90%",
    );
    expect(screen.getByText("revoked")).toBeInTheDocument();
    expect(screen.queryByText("Revoked")).toBeNull();
  });

  it("draws a device's time online as a bar against the whole day, not against the widest device", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.device_uptime, 40, [
          part("Front hall", 50),
          part("Back room", 30),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    const front = (await screen.findByText("Front hall")).closest("li");
    const filled = front?.querySelectorAll("rect")[1];
    expect(filled?.getAttribute("width")).toBe("50");
  });

  it("says why printer downtime reads no value until the opening hours are set", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.printer_offline, 0, {
          reading: { value: 0, complete: false, hidden: true, parts: [] },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(
      await screen.findByText(
        "May be short: printer downtime counts only while the library's opening hours and time zone are set.",
      ),
    ).toBeInTheDocument();
  });

  it("blames the loans' retention, not the opening hours, for a short printer downtime that has a value", async () => {
    api.on(OVERVIEW, {
      body: overview([
        tile(StatisticsMetric.printer_offline, 30, {
          reading: { value: 30, complete: false, hidden: false, parts: [] },
        }),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(
      await screen.findByText(
        "May be short: loans older than the retention period are no longer kept.",
      ),
    ).toBeInTheDocument();
  });

  it("writes each printer's time offline in minutes, by its station and name", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.printer_offline, 45, [
          part("Front hall / Labels", 45),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />);
    expect(
      await screen.findByText("Printers offline while open"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Front hall / Labels").closest("li"),
    ).toHaveTextContent("45 minutes");
  });

  it("names the Lectern figures' parts in German", async () => {
    api.on(OVERVIEW, {
      body: overview([
        withParts(StatisticsMetric.lectern_use, 5, [
          part("searches", 9),
          part("requests", 2),
        ]),
        withParts(StatisticsMetric.visitor_devices, 3, [
          part("revoked", 1),
          part("passes_ended", 2),
        ]),
      ]),
    });
    renderWithProviders(<LibraryStatisticsPage />, { locale: "de" });
    expect(
      await screen.findByText("Anmeldungen an einem Lesepult"),
    ).toBeInTheDocument();
    expect(screen.getByText("Suchen").closest("li")).toHaveTextContent("9");
    expect(screen.getByText("Verbundene Lesepulte")).toBeInTheDocument();
    expect(
      screen.getByText("Abgelaufene Zugänge").closest("li"),
    ).toHaveTextContent("2");
  });

  describe("the devices tab", () => {
    beforeEach(() => {
      api.on(OVERVIEW, {
        body: overview(
          [tile(StatisticsMetric.copies_held, 1)],
          [StatisticsTab.devices],
        ),
      });
      api.on("/api/statistics/tabs/devices", {
        body: overview([tile(StatisticsMetric.visitor_devices, 2)]),
      });
      api.on("/api/statistics/device-uptime", {
        body: {
          period: { start: "2026-11-01", last: "2026-11-30" },
          complete: true,
          first: "2026-11-01",
          devices: [{ station_id: 1, label: "Front hall", shares: [100, 50] }],
        },
      });
    });

    it("draws an admin the devices online by day", async () => {
      const user = userEvent.setup();
      renderWithProviders(<LibraryStatisticsPage isAdmin />);
      await user.click(await screen.findByRole("tab", { name: "Devices" }));
      expect(
        await screen.findByText("Lecterns online by day", { selector: "h2" }),
      ).toBeInTheDocument();
    });

    it("draws a member no uptime strip and asks for none", async () => {
      const user = userEvent.setup();
      renderWithProviders(<LibraryStatisticsPage />);
      await user.click(await screen.findByRole("tab", { name: "Devices" }));
      await screen.findByText("Lecterns joined");
      expect(screen.queryByText("Lecterns online by day")).toBeNull();
      expect(api.lastCall("/api/statistics/device-uptime")).toBeUndefined();
    });
  });
});
