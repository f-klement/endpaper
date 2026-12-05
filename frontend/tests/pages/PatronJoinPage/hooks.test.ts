/** Tests for src/pages/PatronJoinPage/hooks.ts: the refusals. */

import { describe, expect, it } from "vitest";

import { ApiError } from "../../../src/api/mutator";
import { refusalOf } from "../../../src/pages/PatronJoinPage/hooks";

/** A refusal carrying a code beside its sentence, as the server sends one. */
function refused(status: number, code: string) {
  return refusalOf(new ApiError("x", status, undefined, code));
}

describe("refusalOf", () => {
  it("reads every 403 as a code that opens nothing, whatever it says", () => {
    expect(refusalOf(new ApiError("anything", 403))).toBe("badCode");
  });

  it("reads a 404 as patron accounts being off here", () => {
    expect(refusalOf(new ApiError("Not found.", 404))).toBe("notOffered");
  });

  it("reads each refusal code the server sends beside its sentence", () => {
    expect(refused(409, "taken")).toBe("taken");
    expect(refused(400, "too_common")).toBe("tooCommon");
    expect(refused(400, "is_username")).toBe("isUsername");
    expect(refused(400, "is_card_number")).toBe("isCardNumber");
  });

  it("leaves a refusal it has no word for to the server's own sentence", () => {
    expect(refusalOf(new ApiError("Too many tries.", 429))).toBe("other");
    expect(refusalOf(new Error("boom"))).toBe("other");
    expect(refusalOf(null)).toBeNull();
  });
});
