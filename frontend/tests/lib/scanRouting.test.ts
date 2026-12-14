/**
 * @vitest-environment node
 *
 * Tests for src/lib/scanRouting.ts: each mode by each kind of code.
 */

import { describe, expect, it } from "vitest";

import { mint } from "../../src/lib/accession";
import { routeScan } from "../../src/lib/scanRouting";

const LABEL = mint(4711);
const ISBN = "978-0-306-40615-7";
const CANONICAL = "9780306406157";
const UNREADABLE = "not a code";
/** An issued library card number, from the conformance case file. */
const CARD = "41234567895";
/** A copy's existing number, stamped in before the app. */
const EXISTING = "K-1987/4";
/** A desk hold code, in the shape `backend/desk_holds.py` mints. */
const HOLD = "HOLD0123456789ABCDEFGHJK";

describe("routeScan", () => {
  it("looks an ISBN up in acquisition, in its canonical form", () => {
    expect(routeScan("acquire", ISBN)).toEqual({
      to: "lookup",
      isbn: CANONICAL,
    });
  });

  it("refuses a label in acquisition rather than cataloguing the copy twice", () => {
    expect(routeScan("acquire", LABEL)).toEqual({
      to: "refused",
      reason: "label_in_acquisition",
    });
  });

  it("refuses an unreadable code in acquisition", () => {
    expect(routeScan("acquire", UNREADABLE)).toEqual({
      to: "refused",
      reason: "unreadable",
    });
  });

  it("refuses a library card in every mode but the desk, as a card", () => {
    for (const mode of ["acquire", "maintain", "stocktake"] as const)
      expect(routeScan(mode, CARD)).toEqual({
        to: "refused",
        reason: "card_here",
      });
  });

  it("hands the desk a library card as the card, past the wedge's noise", () => {
    expect(routeScan("circulate", `${CARD}\n`)).toEqual({
      to: "card",
      card: CARD,
    });
  });

  it("hands the desk a hold code off a patron's record as a hold, whatever its case", () => {
    expect(routeScan("circulate", ` ${HOLD.toLowerCase()}\n`)).toEqual({
      to: "hold",
      code: HOLD,
    });
  });

  it("hands the desk a hold code one symbol short as read", () => {
    expect(routeScan("circulate", HOLD.slice(0, -1))).toEqual({
      to: "desk",
      scanned: HOLD.slice(0, -1),
    });
  });

  it("hands the desk every code as read, the unreadable included", () => {
    for (const code of [LABEL, ISBN, UNREADABLE])
      expect(routeScan("circulate", code)).toEqual({
        to: "desk",
        scanned: code,
      });
  });

  it("resolves a label or an ISBN in maintenance", () => {
    for (const code of [LABEL, ISBN])
      expect(routeScan("maintain", code)).toEqual({
        to: "resolve",
        scanned: code,
      });
  });

  it("refuses an unreadable code in maintenance", () => {
    expect(routeScan("maintain", UNREADABLE)).toEqual({
      to: "refused",
      reason: "unreadable",
    });
  });

  it("counts a label or an ISBN as a sighting in a stocktake", () => {
    for (const code of [LABEL, ISBN])
      expect(routeScan("stocktake", code)).toEqual({
        to: "sighting",
        code,
      });
  });

  it("refuses an unreadable code in a stocktake", () => {
    expect(routeScan("stocktake", UNREADABLE)).toEqual({
      to: "refused",
      reason: "unreadable",
    });
  });

  it("reads past the noise a keyboard wedge sends around a label", () => {
    expect(routeScan("acquire", `\u001d${LABEL}\n`)).toEqual({
      to: "refused",
      reason: "label_in_acquisition",
    });
  });

  it("asks the server about an existing number in maintenance and a stocktake", () => {
    expect(routeScan("maintain", EXISTING)).toEqual({
      to: "resolve",
      scanned: EXISTING,
    });
    expect(routeScan("stocktake", EXISTING)).toEqual({
      to: "sighting",
      code: EXISTING,
    });
  });

  it("refuses an existing number in acquisition, which looks up ISBNs only", () => {
    expect(routeScan("acquire", EXISTING)).toEqual({
      to: "refused",
      reason: "unreadable",
    });
  });

  it("refuses a misread label or ISBN in maintenance and a stocktake, never asking the server", () => {
    for (const mode of ["maintain", "stocktake"] as const)
      for (const code of ["200000470", "9780306406158"])
        expect(routeScan(mode, code)).toEqual({
          to: "refused",
          reason: "unreadable",
        });
  });
});
