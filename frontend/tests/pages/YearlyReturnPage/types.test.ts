/** Tests for src/pages/YearlyReturnPage/types.ts: how a return's values are shown, typed and written as CSV. */

import { describe, expect, it } from "vitest";

import {
  ReturnMark,
  ReturnSheet,
  ReturnUnit,
  type StatisticsReturnLineOut,
} from "../../../src/api/generated/model";
import { en, type MessageKey } from "../../../src/i18n";
import {
  csvRows,
  lineName,
  shownValue,
  typedValue,
} from "../../../src/pages/YearlyReturnPage/types";

const t = (key: MessageKey) => en[key];

/** The backend's registry of the form's lines, read as text. */
const REGISTRY = import.meta.glob("../../../../backend/yearly_return.py", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

function line(rest: Partial<StatisticsReturnLineOut>): StatisticsReturnLineOut {
  return {
    key: "1",
    sheet: ReturnSheet.dbs,
    section: "I",
    label: "population",
    unit: ReturnUnit.count,
    mark: ReturnMark.computed,
    value: 1,
    computed: 1,
    entered: null,
    complete: true,
    why: null,
    enterable: true,
    entered_at: null,
    ...rest,
  };
}

describe("typedValue", () => {
  it("reads a full time equivalent with a comma as hundredths", () => {
    expect(typedValue("2,5", ReturnUnit.fte)).toBe(250);
  });

  it("refuses a third decimal place on a full time equivalent", () => {
    expect(typedValue("2.125", ReturnUnit.fte)).toBeNull();
  });

  it("refuses 2 on a yes or no line", () => {
    expect(typedValue("2", ReturnUnit.yes_no)).toBeNull();
  });

  it("refuses a fraction where the line counts whole units", () => {
    expect(typedValue("3.5", ReturnUnit.count)).toBeNull();
  });
});

describe("shownValue", () => {
  it("shows a full time equivalent to two places", () => {
    expect(shownValue(425, ReturnUnit.fte, "en", null, t)).toBe("4.25");
  });

  it("shows money in whole units of the currency", () => {
    expect(shownValue(1234, ReturnUnit.money, "en", "EUR", t)).toBe("€1,234");
  });

  it("shows a yes or no line in words", () => {
    expect(shownValue(0, ReturnUnit.yes_no, "en", null, t)).toBe("No");
  });
});

describe("lineName", () => {
  it("shows the label of a line this build has no name for", () => {
    expect(lineName("from_a_newer_form", t)).toBe("from_a_newer_form");
  });

  it("names every line the backend's editions register", () => {
    const source = REGISTRY["../../../../backend/yearly_return.py"] ?? "";
    const labels = [
      ...[
        ...source.matchAll(/_(?:hand|dbs)\("[^"]+", "[IV]+", "([a-z_]+)"/g),
      ].flatMap((found) => found[1] ?? []),
      ...[...source.matchAll(/_iso\("([a-z_]+)"/g)].map(
        (found) => `iso_${found[1] ?? ""}`,
      ),
    ];
    expect(labels.length).toBeGreaterThan(90);
    expect(labels.filter((label) => lineName(label, t) === label)).toEqual([]);
  });
});

describe("csvRows", () => {
  it("writes a full time equivalent in whole posts and leaves a line with no value empty", () => {
    const rows = csvRows(
      {
        year: 2026,
        currency: "EUR",
        ended: true,
        edition: 2025,
        lines: [
          line({
            key: "68",
            label: "staff_fte",
            unit: ReturnUnit.fte,
            value: 250,
          }),
          line({
            key: "51",
            label: "staff_costs",
            unit: ReturnUnit.money,
            value: null,
          }),
        ],
        unmarked: [],
      },
      t,
    );

    expect(rows.slice(1).map((row) => [row[1], row[3], row[4]])).toEqual([
      ["68", 2.5, "Full time equivalents"],
      ["51", null, "EUR"],
    ]);
  });

  it("writes an ISO line with no DBS number", () => {
    const rows = csvRows(
      {
        year: 2026,
        currency: null,
        ended: true,
        edition: 2025,
        lines: [
          line({ key: "stock", sheet: ReturnSheet.iso, label: "iso_stock" }),
        ],
        unmarked: [],
      },
      t,
    );

    expect(rows[1]?.slice(0, 3)).toEqual([
      "ISO 2789 core sheet",
      "",
      "Collection",
    ]);
  });
});
