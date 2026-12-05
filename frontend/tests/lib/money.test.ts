/**
 * @vitest-environment node
 *
 * Touches no DOM, so it needs no jsdom. Building one costs more than this file
 * spends running: measured across the suite, `environment` was 168s of a 245s
 * run, paid once per file.
 */
/**
 * Tests for src/lib/money.ts.
 *
 * A price is stored as an integer count of cents, so every value entered by a
 * person crosses this module. The cases that matter are the ones where a
 * wrong answer is silent: a comma from a German keyboard, and a typo that
 * must not become zero.
 */

import { describe, expect, it } from "vitest";

import { Locale } from "../../src/api/generated/model";
import {
  feeExponent,
  feeForInput,
  formatFee,
  formatMinor,
  formatTotal,
  parseFee,
  parseMinor,
} from "../../src/lib/money";

describe("formatMinor", () => {
  it("shows cents as a decimal", () => {
    expect(formatMinor(1299)).toBe("12.99");
  });

  it("always shows two places, so a column of prices lines up", () => {
    expect(formatMinor(1200)).toBe("12.00");
    expect(formatMinor(5)).toBe("0.05");
  });

  it("shows nothing when there is no price", () => {
    expect(formatMinor(null)).toBe("");
    expect(formatMinor(undefined)).toBe("");
  });

  it("shows a free book as zero rather than as blank", () => {
    expect(formatMinor(0)).toBe("0.00");
  });
});

describe("parseMinor", () => {
  it("reads a decimal price as cents", () => {
    expect(parseMinor("12.99")).toBe(1299);
  });

  it("reads a comma as a decimal separator", () => {
    // What a German keyboard produces, and the same number.
    expect(parseMinor("12,99")).toBe(1299);
  });

  it("reads a whole number", () => {
    expect(parseMinor("12")).toBe(1200);
  });

  it("reads one decimal place", () => {
    expect(parseMinor("12.5")).toBe(1250);
  });

  it("treats an empty field as clearing the price", () => {
    expect(parseMinor("")).toBeNull();
    expect(parseMinor("   ")).toBeNull();
  });

  it("refuses a typo rather than storing zero", () => {
    for (const raw of ["twelve", "12.999", "1 2", "-5", "12.9.9", "€12"]) {
      expect(parseMinor(raw)).toBeUndefined();
    }
  });
});

describe("formatTotal", () => {
  // Intl separates the code from the amount with a no break space.
  it("applies the currency's own exponent, so yen show no decimals", () => {
    expect(formatTotal(150000, "JPY", Locale.en)).toBe("JPY\u00a01,500");
  });

  it("spells the amount in the reader's locale", () => {
    expect(formatTotal(124050, "EUR", Locale.de)).toBe("1.240,50\u00a0EUR");
  });

  it("falls back to the code as written when Intl refuses it", () => {
    expect(formatTotal(1299, "=A1", Locale.en)).toBe("12.99 =A1");
  });
});

describe("formatFee", () => {
  it("shows a fee at its currency's own number of decimals", () => {
    expect(formatFee(150, "EUR", 2, Locale.en)).toContain("1.50");
    expect(formatFee(150, "JPY", 0, Locale.en)).toContain("150");
    expect(formatFee(150, "JPY", 0, Locale.en)).not.toContain(".");
  });

  it("shows a fee with the German decimal comma", () => {
    expect(formatFee(150, "EUR", 2, Locale.de)).toContain("1,50");
  });

  it("falls back to the amount and the code for a code Intl refuses", () => {
    expect(formatFee(150, "not a code", 2, Locale.en)).toBe("1.50 not a code");
  });

  it("counts in the currency's own minor unit, three places for dinars", () => {
    expect(formatFee(1500, "KWD", 3, Locale.en)).toMatch(/^KWD\s1\.500$/);
  });

  it("falls back to the code's own places where no exponent is known", () => {
    expect(formatFee(10, "JPY", null, Locale.en)).toMatch(/^JPY\s10$/);
  });
});

describe("parseFee", () => {
  it("reads a German decimal comma", () => {
    expect(parseFee("1,50", 2, Locale.de)).toBe(150);
  });

  it("refuses a comma in English rather than reading it as a decimal", () => {
    expect(parseFee("1,50", 2, Locale.en)).toBeUndefined();
  });

  it("refuses more decimals than the currency has", () => {
    expect(parseFee("1.005", 2, Locale.en)).toBeUndefined();
    expect(parseFee("1.5", 0, Locale.en)).toBeUndefined();
  });

  it("reads an empty box as no fee", () => {
    expect(parseFee("  ", 2, Locale.en)).toBeNull();
  });

  it("joins the digits rather than multiplying a float", () => {
    expect(parseFee("8.29", 2, Locale.en)).toBe(829);
  });

  it("refuses a sign, a letter or a second separator", () => {
    for (const raw of ["-1", "1a", "1.2.3", ".", "1 000"]) {
      expect(parseFee(raw, 2, Locale.en)).toBeUndefined();
    }
  });

  it("round trips every stored fee through the input box in each locale", () => {
    for (const locale of [Locale.en, Locale.de]) {
      for (const [minor, exponent] of [
        [0, 2],
        [5, 2],
        [150, 2],
        [123456, 2],
        [150, 0],
        [7, 3],
      ] as const) {
        const box = feeForInput(minor, exponent, locale);
        expect(parseFee(box, exponent, locale)).toBe(minor);
      }
    }
  });
});

describe("feeForInput", () => {
  it("holds a missing fee as an empty box", () => {
    expect(feeForInput(null, 2, Locale.en)).toBe("");
  });

  it("pads a fee below one unit with a leading zero", () => {
    expect(feeForInput(5, 2, Locale.de)).toBe("0,05");
  });
});

describe("feeExponent", () => {
  it("passes an exponent the server can store", () => {
    expect([0, 2, 3].map(feeExponent)).toEqual([0, 2, 3]);
  });

  it("reads an exponent outside 0 to 3 as no currency", () => {
    expect([-1, 4, 1e9, 1.5, null].map(feeExponent)).toEqual([
      null,
      null,
      null,
      null,
      null,
    ]);
  });
});
