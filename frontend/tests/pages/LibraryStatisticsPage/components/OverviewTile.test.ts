/** Tests for src/pages/LibraryStatisticsPage/components/OverviewTile.tsx: the change against the comparison, the sizes, the minutes, the hours and the percent. */

import { describe, expect, it } from "vitest";

import {
  bytes,
  change,
  hours,
  hundredths,
  minutes,
  percent,
} from "../../../../src/pages/LibraryStatisticsPage/components/OverviewTile";

function reading(value: number) {
  return { value, complete: true, hidden: false, parts: [] };
}

function inCents(value: number) {
  return `${value / 100} EUR`;
}

describe("change", () => {
  it("gives a rise its sign and its share of the earlier figure", () => {
    expect(change(reading(12), reading(10), "en")).toBe("+2 (+20%)");
  });

  it("gives a fall its sign", () => {
    expect(change(reading(5), reading(10), "en")).toBe("-5 (-50%)");
  });

  it("gives no share against an earlier figure of nothing", () => {
    expect(change(reading(3), reading(0), "en")).toBe("+3");
  });

  it("writes no sign on no change", () => {
    expect(change(reading(4), reading(4), "en")).toBe("0 (0%)");
  });

  it("writes the difference in the unit it is handed, signed", () => {
    expect(change(reading(50), reading(200), "en", inCents)).toBe(
      "-1.5 EUR (-75%)",
    );
  });
});

describe("bytes", () => {
  it("writes a size under a kilobyte in bytes", () => {
    expect(bytes(999, "en")).toBe("999 byte");
  });

  it("writes a size in the largest decimal unit it reaches", () => {
    expect(bytes(2_340_000_000, "en")).toBe("2.3 GB");
  });

  it("stops at terabytes however large the size", () => {
    expect(bytes(5_000_000_000_000_000, "en")).toBe("5,000 TB");
  });
});

describe("hundredths", () => {
  it("writes a ratio sent in hundredths with two decimals", () => {
    expect(hundredths(125, "en")).toBe("1.25");
  });

  it("writes the decimal comma in German", () => {
    expect(hundredths(7, "de")).toBe("0,07");
  });
});

describe("minutes", () => {
  it("writes a wait in whole minutes", () => {
    expect(minutes(95, "en")).toBe("95 minutes");
  });
});

describe("percent", () => {
  it("writes a whole percent", () => {
    expect(percent(45, "en")).toBe("45%");
  });
});

describe("hours", () => {
  it("writes minutes as hours, to one decimal", () => {
    expect(hours(750, "en")).toBe("12.5 hours");
  });

  it("writes them in German", () => {
    expect(hours(750, "de")).toBe("12,5 Stunden");
  });
});
