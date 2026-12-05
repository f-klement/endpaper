/**
 * Tests for src/pages/PatronsPage/types: what a fee is called, on the desk and
 * on the receipt.
 */

import { describe, expect, it } from "vitest";

import { FeeKind, Locale, type FeeOut } from "../../../src/api/generated/model";
import { interpolate, type Translate } from "../../../src/i18n";
import { en } from "../../../src/i18n/en";
import { ApiError } from "../../../src/api/mutator";
import { feeTitle, refundRefusal } from "../../../src/pages/PatronsPage/types";

const english: Translate = (key, params) =>
  interpolate(en[key], params ?? {}, Locale.en);

function fee(overrides: Partial<FeeOut>): FeeOut {
  return {
    id: 1,
    kind: FeeKind.manual,
    currency: "EUR",
    amount_minor: 250,
    paid_minor: 0,
    forgiven_minor: 0,
    owed_minor: 250,
    late_days: null,
    charged_days: null,
    reason: null,
    charged_at: "2026-11-20T10:00:00Z",
    loan: null,
    ...overrides,
  };
}

const LOAN = { withheld: false, book_id: 42, title: "Dune" };

describe("feeTitle", () => {
  it("reads a hand charge by its reason", () => {
    expect(feeTitle(fee({ reason: "Lost card" }), english)).toBe(
      "Charge: Lost card",
    );
  });

  it("calls a hand charge whose reason was not sent a charge by hand", () => {
    expect(feeTitle(fee({}), english)).toBe("Charge by hand");
  });

  it("names a late fee by its loan's title", () => {
    expect(feeTitle(fee({ kind: FeeKind.overdue, loan: LOAN }), english)).toBe(
      "Late return of Dune",
    );
  });

  it("says only a late return where the loan has gone", () => {
    expect(feeTitle(fee({ kind: FeeKind.overdue }), english)).toBe(
      "Late return",
    );
  });

  it("names a withheld title as not shown, in the words the caller picks", () => {
    const withheld = fee({
      kind: FeeKind.overdue,
      loan: { withheld: true, title: null },
    });
    expect([
      feeTitle(withheld, english),
      feeTitle(withheld, english, "patronReceipt.withheldTitle"),
    ]).toEqual([
      "Late return of a copy not shown to you",
      "Late return of a copy not shown here",
    ]);
  });

  it("names a loan sent with no title as not shown rather than blank", () => {
    const untitled = fee({
      kind: FeeKind.overdue,
      loan: { withheld: false, title: null },
    });
    expect(feeTitle(untitled, english)).toBe(
      "Late return of a copy not shown to you",
    );
  });

  it("names a replacement and a processing fee by their loan's title", () => {
    const titled = [FeeKind.replacement, FeeKind.processing].map((kind) =>
      feeTitle(fee({ kind, loan: LOAN }), english),
    );
    expect(titled).toEqual(["Replacement of Dune", "Processing of Dune"]);
  });

  it("says a lost copy where the replacement's loan has gone", () => {
    expect(feeTitle(fee({ kind: FeeKind.replacement }), english)).toBe(
      "Replacement of a lost copy",
    );
  });

  it("calls a card fee the yearly card fee", () => {
    expect(feeTitle(fee({ kind: FeeKind.card_fee }), english)).toBe(
      "Yearly card fee",
    );
  });
});

describe("refundRefusal", () => {
  it("words a 422 as more than is due back", () => {
    const refused = new ApiError("That is more than is due back.", 422);
    expect(refundRefusal(refused, english)).toBe(
      en["patronFees.refused.overRefund"],
    );
  });

  it("words a refusal with a code the desk knows by that code", () => {
    const refused = new ApiError("Voided.", 409, undefined, "refund_voided");
    expect(refundRefusal(refused, english)).toBe(
      en["patronFees.refused.refundVoided"],
    );
  });
});
