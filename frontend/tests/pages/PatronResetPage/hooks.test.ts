/** Tests for src/pages/PatronResetPage/hooks.ts: what each refusal means. */

import { describe, expect, it } from "vitest";

import { ApiError } from "../../../src/api/mutator";
import {
  requestRefusalOf,
  resetRefusalOf,
} from "../../../src/pages/PatronResetPage/hooks";

describe("requestRefusalOf", () => {
  it("reads a 429 as too many and a 404 as patron accounts being off", () => {
    expect(requestRefusalOf(new ApiError("x", 429))).toBe("tooMany");
    expect(requestRefusalOf(new ApiError("x", 404))).toBe("notOffered");
  });

  it("leaves anything else to the server's own sentence", () => {
    expect(requestRefusalOf(new ApiError("x", 500))).toBe("other");
    expect(requestRefusalOf(new Error("boom"))).toBe("other");
    expect(requestRefusalOf(null)).toBeNull();
  });
});

/** A 400 carrying a code beside its sentence, as the server sends one. */
function refused(code: string) {
  return resetRefusalOf(new ApiError("x", 400, undefined, code));
}

describe("resetRefusalOf", () => {
  it("reads every 403 as a code that sets nothing, whatever it says", () => {
    expect(resetRefusalOf(new ApiError("anything", 403))).toBe("badCode");
  });

  it("reads each password refusal code the server sends beside its sentence", () => {
    expect(refused("too_common")).toBe("tooCommon");
    expect(refused("is_username")).toBe("isUsername");
    expect(refused("is_card_number")).toBe("isCardNumber");
  });

  it("reads a 429 as too many and a 404 as patron accounts being off", () => {
    expect(resetRefusalOf(new ApiError("x", 429))).toBe("tooMany");
    expect(resetRefusalOf(new ApiError("x", 404))).toBe("notOffered");
  });

  it("leaves a refusal it has no word for to the server's own sentence", () => {
    expect(refused("other")).toBe("other");
    expect(resetRefusalOf(new Error("boom"))).toBe("other");
    expect(resetRefusalOf(null)).toBeNull();
  });
});
