/**
 * Tests for src/lib/openingHours.
 *
 * Every date is built in the suite's own zone, as the terminal's clock would
 * give it, and passed in: the module reads no clock.
 */

import { describe, expect, it } from "vitest";

import { Locale, type OpeningHours } from "../../src/api/generated/model";
import { interpolate, type Translate } from "../../src/i18n";
import { de } from "../../src/i18n/de";
import { en } from "../../src/i18n/en";
import {
  closureCloses,
  closureFault,
  hoursOn,
  localDay,
  refusesTable,
  spanFault,
  todayLine,
} from "../../src/lib/openingHours";

const english: Translate = (key, params) =>
  interpolate(en[key], params ?? {}, Locale.en);
const german: Translate = (key, params) =>
  interpolate(de[key], params ?? {}, Locale.de);

/** Wednesday 24 December 2025, mid morning where the terminal stands. */
const CHRISTMAS_EVE = new Date(2025, 11, 24, 10, 0);

const HOURS: OpeningHours = {
  week: {
    wed: [
      { opens: "09:00", closes: "13:00" },
      { opens: "14:00", closes: "18:00" },
    ],
    sun: [],
  },
  exceptions: [
    { on: "2025-12-24", spans: [{ opens: "09:00", closes: "12:00" }] },
  ],
};

describe("hoursOn", () => {
  it("takes a dated exception over its weekday", () => {
    expect(hoursOn(HOURS, CHRISTMAS_EVE)).toEqual([
      { opens: "09:00", closes: "12:00" },
    ]);
  });

  it("takes the weekday on a day with no exception", () => {
    expect(hoursOn(HOURS, new Date(2025, 11, 17, 10, 0))).toHaveLength(2);
  });

  it("reads a Sunday as the week's last day", () => {
    expect(hoursOn(HOURS, new Date(2025, 11, 21, 10, 0))).toEqual([]);
  });

  it("takes the terminal's weekday in the evening, when UTC is on the next day", () => {
    // 20:00 on Wednesday 17 December in the suite's zone is Thursday in UTC.
    expect(hoursOn(HOURS, new Date(2025, 11, 17, 20, 0))).toHaveLength(2);
  });

  it("takes the terminal's date for an exception in the evening, when UTC is on the next day", () => {
    expect(hoursOn(HOURS, new Date(2025, 11, 24, 20, 0))).toEqual([
      { opens: "09:00", closes: "12:00" },
    ]);
  });

  it("answers null where no table was entered", () => {
    expect(hoursOn(null, CHRISTMAS_EVE)).toBeNull();
  });
});

describe("todayLine", () => {
  it("lists today's spans in the reader's language", () => {
    const usual = new Date(2025, 11, 17, 10, 0);
    expect(todayLine(HOURS, usual, Locale.de, german)).toBe(
      "Heute geöffnet 9:00 bis 13:00, 14:00 bis 18:00",
    );
  });

  it("reads an empty day as closed", () => {
    const sunday = new Date(2025, 11, 21, 10, 0);
    expect(todayLine(HOURS, sunday, Locale.en, english)).toBe("Closed today");
  });

  it("hides the line where no table was entered", () => {
    expect(todayLine(undefined, CHRISTMAS_EVE, Locale.en, english)).toBeNull();
  });
});

describe("localDay", () => {
  it("writes the terminal's own date as the API keys one", () => {
    expect(localDay(new Date(2026, 0, 5, 23, 59))).toBe("2026-01-05");
  });
});

describe("spanFault", () => {
  it("finds no fault in a time not yet typed, which the form refuses itself", () => {
    expect(spanFault([{ opens: "09:00", closes: "" }])).toBeNull();
  });

  it("finds spans that touch acceptable, as the server does", () => {
    expect(
      spanFault([
        { opens: "13:00", closes: "18:00" },
        { opens: "09:00", closes: "13:00" },
      ]),
    ).toBeNull();
  });
});

describe("refusesTable", () => {
  it("refuses nothing where no table is sent", () => {
    expect(refusesTable(null)).toBe(false);
  });

  it("refuses an exception whose spans overlap", () => {
    const overlapping = [
      { opens: "09:00", closes: "13:00" },
      { opens: "12:00", closes: "14:00" },
    ];
    expect(
      refusesTable({
        week: {},
        exceptions: [{ on: "2030-12-24", spans: overlapping }],
      }),
    ).toBe(true);
  });
});

describe("refusesTable over closures", () => {
  it("refuses a closure that ends before it starts", () => {
    expect(
      refusesTable({
        week: {},
        closures: [{ first: "2030-08-10", last: "2030-08-01" }],
      }),
    ).toBe(true);
  });
});

/** Wednesday 24 December 2025 to Tuesday 6 January 2026, every year. */
const WINTER = { first: "2025-12-24", last: "2026-01-06", yearly: true };

describe("hoursOn with closures", () => {
  it("reads a day a closure closes as closed", () => {
    const winter = { week: HOURS.week, closures: [WINTER] };
    expect(hoursOn(winter, new Date(2025, 11, 31, 10, 0))).toEqual([]);
  });

  it("takes a dated exception over a closure", () => {
    const hours = { ...HOURS, closures: [WINTER] };
    expect(hoursOn(hours, CHRISTMAS_EVE)).toEqual([
      { opens: "09:00", closes: "12:00" },
    ]);
  });
});

describe("closureCloses", () => {
  it("closes each day of a run once and neither side of it", () => {
    const once = { first: "2030-08-01", last: "2030-08-14" };
    expect(
      ["2030-07-31", "2030-08-01", "2030-08-14", "2030-08-15"].map((day) =>
        closureCloses(once, day),
      ),
    ).toEqual([false, true, true, false]);
  });

  it("closes a yearly run over New Year in a later year, and not before its first", () => {
    expect(
      ["2030-01-03", "2030-12-24", "2030-01-07", "2025-01-03"].map((day) =>
        closureCloses(WINTER, day),
      ),
    ).toEqual([true, true, false, false]);
  });

  it("closes a yearly one from 29 February only in a leap year", () => {
    const leap = { first: "2028-02-29", yearly: true };
    expect(
      ["2032-02-29", "2029-02-28", "2029-03-01"].map((day) =>
        closureCloses(leap, day),
      ),
    ).toEqual([true, false, false]);
  });

  it("closes none of a yearly run from 29 February in a common year, though it reaches into March", () => {
    // A common year has no turn of it at all, as the server's `Closure._turns`
    // skips one; read from a 29 February that is not there, the turn would
    // start on 1 March instead.
    const leap = { first: "2028-02-29", last: "2028-03-03", yearly: true };
    expect(
      ["2029-03-01", "2029-03-03", "2032-03-01"].map((day) =>
        closureCloses(leap, day),
      ),
    ).toEqual([false, false, true]);
  });

  it("ends a yearly run over the end of February on its own date in a common year", () => {
    const spring = { first: "2024-02-20", last: "2024-03-05", yearly: true };
    expect(
      ["2025-03-05", "2025-03-06"].map((day) => closureCloses(spring, day)),
    ).toEqual([true, false]);
  });

  it("ends a yearly run over the end of February on its own date in a leap year", () => {
    const winter = { first: "2025-12-01", last: "2026-03-01", yearly: true };
    expect(
      ["2028-03-01", "2028-03-02"].map((day) => closureCloses(winter, day)),
    ).toEqual([true, false]);
  });

  it("ends a yearly run to 29 February on the 28th in a common year", () => {
    const february = { first: "2024-02-20", last: "2024-02-29", yearly: true };
    expect(
      ["2025-02-28", "2025-03-01", "2028-02-29"].map((day) =>
        closureCloses(february, day),
      ),
    ).toEqual([true, false, true]);
  });
});

describe("closureFault", () => {
  it("finds a run past 366 days too long and the bound itself acceptable", () => {
    expect(closureFault({ first: "2030-01-01", last: "2031-01-02" })).toBe(
      "tooLong",
    );
    expect(
      closureFault({ first: "2030-01-01", last: "2031-01-01" }),
    ).toBeNull();
  });
});
