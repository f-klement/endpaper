/**
 * @vitest-environment node
 *
 * Pure rules, no DOM.
 */
/**
 * Tests for src/pages/SettingsPage/LibrarySettingsPage/fees.ts.
 *
 * The grid draws each empty cell with the rule it falls through to, so a
 * wrong arm here shows an admin the wrong fee without any error.
 */

import { describe, expect, it } from "vitest";

import {
  FeePer,
  Locale,
  type FeeRuleOut,
} from "../../../../src/api/generated/model";
import {
  currentRule,
  fallsThroughTo,
  termsBody,
  type RuleKey,
} from "../../../../src/pages/SettingsPage/LibrarySettingsPage/fees";

let nextId = 1;

function rule(
  category: number | null,
  collection: number | null,
  superseded = false,
  amount: number | null = 10,
): FeeRuleOut {
  return {
    id: nextId++,
    category_id: category,
    collection_id: collection,
    amount_minor: amount,
    per: FeePer.day,
    grace_days: 0,
    cap_minor: null,
    skip_closed_days: false,
    created_at: "2026-11-01T00:00:00Z",
    superseded_at: superseded ? "2026-11-02T00:00:00Z" : null,
  };
}

const CELL: RuleKey = { category: 1, collection: 2 };

describe("fallsThroughTo", () => {
  it("falls from a cell to its category's own rule first", () => {
    const rules = [rule(1, null), rule(null, 2), rule(null, null)];
    expect(fallsThroughTo(rules, CELL)).toEqual({
      category: 1,
      collection: null,
    });
  });

  it("falls from a cell to its collection's rule when the category has none", () => {
    const rules = [rule(null, 2), rule(null, null)];
    expect(fallsThroughTo(rules, CELL)).toEqual({
      category: null,
      collection: 2,
    });
  });

  it("falls from a cell to the default when neither side has a rule", () => {
    expect(fallsThroughTo([rule(null, null)], CELL)).toEqual({
      category: null,
      collection: null,
    });
  });

  it("falls from a category row straight to the default", () => {
    const rules = [rule(null, 2), rule(null, null)];
    expect(fallsThroughTo(rules, { category: 1, collection: null })).toEqual({
      category: null,
      collection: null,
    });
  });

  it("falls from a collection column straight to the default", () => {
    const rules = [rule(1, null), rule(null, null)];
    expect(fallsThroughTo(rules, { category: null, collection: 2 })).toEqual({
      category: null,
      collection: null,
    });
  });

  it("has nothing below the default", () => {
    expect(
      fallsThroughTo([rule(null, null)], { category: null, collection: null }),
    ).toBeNull();
  });

  it("falls through to nothing when no rule is set anywhere", () => {
    expect(fallsThroughTo([], CELL)).toBeNull();
  });

  it("stops at a free category rule even where the collection charges", () => {
    const rules = [
      rule(1, null, false, null),
      rule(null, 2, false, 75),
      rule(null, null, false, 20),
    ];
    expect(fallsThroughTo(rules, CELL)).toEqual({
      category: 1,
      collection: null,
    });
  });

  it("skips a superseded rule when falling through", () => {
    const rules = [rule(1, null, true), rule(null, null)];
    expect(fallsThroughTo(rules, CELL)).toEqual({
      category: null,
      collection: null,
    });
  });
});

describe("currentRule", () => {
  it("finds only the rule still in force for a key", () => {
    const old = rule(1, 2, true);
    const now = rule(1, 2);
    expect(currentRule([old, now], CELL)).toBe(now);
  });
});

describe("termsBody", () => {
  const draft = {
    amount: "0,50",
    per: FeePer.week,
    grace: "",
    cap: "",
    skipClosedDays: true,
  };

  it("sends typed terms in minor units with an empty grace as zero", () => {
    expect(termsBody(draft, 2, Locale.de)).toEqual({
      amount_minor: 50,
      per: FeePer.week,
      grace_days: 0,
      cap_minor: null,
      skip_closed_days: true,
    });
  });

  it("names the amount as the problem when none is typed", () => {
    expect(termsBody({ ...draft, amount: "" }, 2, Locale.de)).toBe("amount");
  });

  it("names the grace as the problem when it is not a small whole number", () => {
    expect(termsBody({ ...draft, grace: "1.5" }, 2, Locale.de)).toBe("grace");
  });

  it("names the grace as the problem when it is over the server's thirty days", () => {
    expect(termsBody({ ...draft, grace: "31" }, 2, Locale.de)).toBe("grace");
  });

  it("sends thirty grace days, the server's most", () => {
    expect(termsBody({ ...draft, grace: "30" }, 2, Locale.de)).toMatchObject({
      grace_days: 30,
    });
  });

  it("names the cap as the problem when it cannot be read", () => {
    expect(termsBody({ ...draft, cap: "x" }, 2, Locale.de)).toBe("cap");
  });
});
