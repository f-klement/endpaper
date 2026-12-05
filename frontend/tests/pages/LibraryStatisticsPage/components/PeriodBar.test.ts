/** Tests for src/pages/LibraryStatisticsPage/components/PeriodBar.tsx: the day arithmetic. */

import { describe, expect, it } from "vitest";

import { dayBeside } from "../../../../src/pages/LibraryStatisticsPage/components/PeriodBar";

describe("dayBeside", () => {
  it("steps back across a month end", () => {
    expect(dayBeside("2026-03-01", -1)).toBe("2026-02-28");
  });

  it("steps forward across a year end", () => {
    expect(dayBeside("2026-12-31", 1)).toBe("2027-01-01");
  });

  it("keeps the day across a change of summer time", () => {
    expect(dayBeside("2026-03-29", 1)).toBe("2026-03-30");
  });
});
