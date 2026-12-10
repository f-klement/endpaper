/** Tests for src/pages/YearlyReturnPage: one year's return, its hand entry, and how the stock is sorted. */

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import {
  DbsCategory,
  ReturnMark,
  ReturnSheet,
  ReturnUnit,
  ReturnWhy,
  type StatisticsReturnLineOut,
  type StatisticsReturnMappingsOut,
  type StatisticsReturnOut,
} from "../../../src/api/generated/model";
import YearlyReturnPage from "../../../src/pages/YearlyReturnPage";
import { mockApi, renderWithProviders, type MockApi } from "../../utils";

const RETURN = "/api/statistics/return/2025";
const MAPPINGS = "/api/statistics/return/mappings";

let api: MockApi;

function line(rest: Partial<StatisticsReturnLineOut>): StatisticsReturnLineOut {
  return {
    key: "12",
    sheet: ReturnSheet.dbs,
    section: "II",
    label: "visits",
    unit: ReturnUnit.count,
    mark: ReturnMark.computed,
    value: 5400,
    computed: 5400,
    entered: null,
    complete: true,
    why: null,
    enterable: true,
    entered_at: null,
    ...rest,
  };
}

function found(rest: Partial<StatisticsReturnOut> = {}): StatisticsReturnOut {
  return {
    year: 2025,
    currency: "EUR",
    ended: true,
    edition: 2025,
    lines: [
      line({}),
      line({
        key: "69",
        section: "V",
        label: "librarians",
        unit: ReturnUnit.fte,
        mark: ReturnMark.not_available,
        value: null,
        computed: null,
        why: ReturnWhy.by_hand,
      }),
      line({
        key: "visits",
        sheet: ReturnSheet.iso,
        section: "",
        label: "iso_visits",
        enterable: false,
      }),
    ],
    unmarked: [],
    ...rest,
  };
}

const MAPPED: StatisticsReturnMappingsOut = {
  collections: [
    { id: 3, name: "Young readers", category: null, marked: false },
  ],
  places: [{ key: "cellar", copies: 40, closed: false }],
};

beforeEach(() => {
  api = mockApi();
  api.on(RETURN, { body: found() });
  api.on(MAPPINGS, { body: MAPPED });
});

function renderTheReturn() {
  return renderWithProviders(<YearlyReturnPage />, {
    route: "/statistics/return?year=2025",
  });
}

describe("YearlyReturnPage", () => {
  it("reads the year the address names, as the yearly mail links it", async () => {
    renderTheReturn();
    expect(await screen.findAllByText("Visits")).not.toHaveLength(0);
    expect(api.lastCall(RETURN)?.url).toContain("/return/2025");
  });

  it("writes a year as a year, with no thousands separator", async () => {
    renderTheReturn();
    expect(
      await screen.findByText(/on the DBS form of 2025,/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Yearly return 2025" }),
    ).toBeInTheDocument();
  });

  it("takes a year typed in after the field is cleared", async () => {
    api.on("/api/statistics/return/2024", { body: found({ year: 2024 }) });
    renderTheReturn();
    const field = await screen.findByLabelText("Year");
    fireEvent.change(field, { target: { value: "" } });
    expect(field).toHaveValue(null);
    fireEvent.change(field, { target: { value: "2024" } });
    await waitFor(() =>
      expect(api.lastCall("/api/statistics/return/2024")).toBeDefined(),
    );
    expect(field).toHaveValue(2024);
  });

  it("shows a computed line's value and a hand line's reason", async () => {
    renderTheReturn();
    // The DBS sheet comes first, and its visits line before the ISO one.
    const [visits] = await screen.findAllByText("Visits");
    const row = visits?.closest("tr");
    expect(row).toHaveTextContent("5,400");
    expect(row).toHaveTextContent("Computed");
    const librarians = screen.getByText("Librarians").closest("tr");
    expect(librarians).toHaveTextContent("To type in");
  });

  it("sends a full time equivalent typed with a comma in hundredths", async () => {
    api.on(`${RETURN}/figures/69`, { body: found() }, "PUT");
    renderTheReturn();
    fireEvent.change(await screen.findByLabelText("Value for Librarians"), {
      target: { value: "1,5" },
    });
    fireEvent.submit(screen.getByLabelText("Value for Librarians"));
    await waitFor(() =>
      expect(api.lastCall(`${RETURN}/figures/69`, "PUT")?.body).toEqual({
        value: 150,
      }),
    );
  });

  it("removes a typed value, so the computed one stands again", async () => {
    api.on(RETURN, {
      body: found({
        lines: [line({ mark: ReturnMark.entered, entered: 6000, value: 6000 })],
      }),
    });
    api.on(`${RETURN}/figures/12`, { body: found() }, "DELETE");
    renderTheReturn();
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Remove the value typed for Visits",
      }),
    );
    await waitFor(() =>
      expect(api.lastCall(`${RETURN}/figures/12`, "DELETE")).toBeDefined(),
    );
  });

  it("offers no entry on an ISO line repeating a DBS one", async () => {
    renderTheReturn();
    await screen.findByText("ISO 2789 core sheet");
    expect(screen.getByText("Repeats the DBS line")).toBeInTheDocument();
    expect(screen.getAllByLabelText(/^Value for/)).toHaveLength(2);
  });

  it("calls a return for a year not yet ended a draft", async () => {
    api.on(RETURN, { body: found({ ended: false }) });
    renderTheReturn();
    expect(
      await screen.findByText(/The year has not ended, so this is a draft\./),
    ).toBeInTheDocument();
  });

  it("marks a collection as children's and youth books", async () => {
    const path = `${MAPPINGS}/collections/3`;
    api.on(path, { body: MAPPED }, "PUT");
    renderTheReturn();
    fireEvent.change(await screen.findByLabelText("Young readers"), {
      target: { value: "children" },
    });
    await waitFor(() =>
      expect(api.lastCall(path, "PUT")?.body).toEqual({ category: "children" }),
    );
  });

  it("asks the year's return again once a mapping is saved, since its stock lines read it", async () => {
    const path = `${MAPPINGS}/collections/3`;
    api.on(path, { body: MAPPED }, "PUT");
    const asked = () =>
      api.calls.filter(
        ({ url, method }) => url.includes(RETURN) && method === "GET",
      ).length;
    renderTheReturn();
    await screen.findAllByText("Visits");
    const young = await screen.findByLabelText("Young readers");
    const before = asked();
    fireEvent.change(young, { target: { value: "children" } });
    await waitFor(() => expect(asked()).toBe(before + 1));
  });

  it("reads a collection nobody has marked as not marked yet, an answer it cannot be given back", async () => {
    renderTheReturn();
    const young =
      await screen.findByLabelText<HTMLSelectElement>("Young readers");
    expect(young.value).toBe("unmarked");
    const unmarked = screen.getByRole<HTMLOptionElement>("option", {
      name: "Not marked yet",
    });
    expect(unmarked.disabled).toBe(true);
  });

  it("marks a collection not children's, and reads one stored under another category as not", async () => {
    api.on(MAPPINGS, {
      body: {
        ...MAPPED,
        collections: [
          {
            id: 3,
            name: "Young readers",
            category: DbsCategory.children,
            marked: true,
          },
          {
            id: 4,
            name: "Novels",
            category: DbsCategory.fiction,
            marked: true,
          },
        ],
      },
    });
    const path = `${MAPPINGS}/collections/3`;
    api.on(path, { body: MAPPED }, "PUT");
    renderTheReturn();
    const young =
      await screen.findByLabelText<HTMLSelectElement>("Young readers");
    const novels = screen.getByLabelText<HTMLSelectElement>("Novels");
    expect([young.value, novels.value]).toEqual(["children", "not"]);
    expect(screen.queryByRole("option", { name: "Not marked yet" })).toBeNull();
    fireEvent.change(young, { target: { value: "not" } });
    await waitFor(() =>
      expect(api.lastCall(path, "PUT")?.body).toEqual({ category: null }),
    );
  });

  it("names the collections nobody has marked, which leave lines 24 and 25 partial", async () => {
    api.on(RETURN, { body: found({ unmarked: [3, 9] }) });
    renderTheReturn();
    const title = await screen.findByText(/Lines 24 and 25 are partial/);
    const notice = title.parentElement as HTMLElement;
    await waitFor(() =>
      expect(
        within(notice)
          .getAllByRole("listitem")
          .map((item) => item.textContent),
      ).toEqual([
        "Young readers",
        "A collection deleted since, which can no longer be marked: type lines 24 and 25 in",
      ]),
    );
  });

  it("says nothing of unmarked collections where the year counts none", async () => {
    renderTheReturn();
    await screen.findAllByText("Visits");
    expect(screen.queryByText(/Lines 24 and 25 are partial/)).toBeNull();
  });

  it("marks a location closed stacks", async () => {
    const path = `${MAPPINGS}/places`;
    api.on(path, { body: MAPPED }, "PUT");
    renderTheReturn();
    fireEvent.click(await screen.findByLabelText("cellar, 40 copies"));
    await waitFor(() =>
      expect(api.lastCall(path, "PUT")?.body).toEqual({
        location: "cellar",
        closed: true,
      }),
    );
  });
});
