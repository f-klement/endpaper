/** Tests for src/lib/codeFragment.ts: the code a patron's link carries. */

import { describe, expect, it } from "vitest";

import { codeInFragment } from "../../src/lib/codeFragment";

describe("codeInFragment", () => {
  it("reads the code a link carries after #code=", () => {
    expect(codeInFragment("#code=ABCD-EFGH-JKMN")).toBe("ABCD-EFGH-JKMN");
  });

  it("decodes a code the link escaped", () => {
    expect(codeInFragment("#code=ABCD%20EFGH")).toBe("ABCD EFGH");
  });

  it("reads nothing from a fragment that is not a code", () => {
    expect(codeInFragment("")).toBe("");
    expect(codeInFragment("#top")).toBe("");
    expect(codeInFragment("#code=a&other=b")).toBe("");
  });

  it("reads nothing from an escape that does not decode, rather than throwing", () => {
    expect(codeInFragment("#code=%E0%A4%A")).toBe("");
  });
});
