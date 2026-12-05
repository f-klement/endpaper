/**
 * Tests for src/lib/shelfWalked: what a stocktake walk is called wherever it
 * is listed.
 */

import { describe, expect, it } from "vitest";

import { Locale } from "../../src/api/generated/model";
import { interpolate, type Translate } from "../../src/i18n";
import { en } from "../../src/i18n/en";
import { shelfWalked } from "../../src/lib/shelfWalked";

const english: Translate = (key, params) =>
  interpolate(en[key], params ?? {}, Locale.en);

describe("shelfWalked", () => {
  it("names the location a walk checks", () => {
    expect(shelfWalked("Hall", null, english)).toBe("Hall");
  });

  it("names the collection a walk with no location checks, marked as one", () => {
    expect(shelfWalked(null, "Reserve", english)).toBe("Reserve (collection)");
  });

  it("calls a collection the server no longer names one no longer shown", () => {
    expect(shelfWalked(null, null, english)).toBe(
      "Collection (no longer shown)",
    );
  });
});
