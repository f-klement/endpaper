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
