/** Tests for src/lib/visit.ts: which paths are the Lectern's, and its enrolment address. */

import { describe, expect, it } from "vitest";

import {
  isVisitPath,
  lecternEnrolmentAddress,
  lecternPreference,
} from "../../src/lib/visit";

describe("the Lectern's paths", () => {
  it("are /visit and everything under it", () => {
    expect(isVisitPath("/visit")).toBe(true);
    expect(isVisitPath("/visit/enrol")).toBe(true);
  });

  it("are not a path that only starts with the same letters", () => {
    expect(isVisitPath("/visitors")).toBe(false);
    expect(isVisitPath("/")).toBe(false);
  });
});

describe("the Lectern's enrolment address", () => {
  it("carries the secret in the fragment, which a browser never sends", () => {
    const address = new URL(
      lecternEnrolmentAddress("https://lib.example", "s3cret"),
    );
    expect(address.pathname).toBe("/visit/enrol");
    expect(address.hash).toBe("#s3cret");
    expect(address.search).toBe("");
  });
});

describe("the Lectern marker", () => {
  it("reads a blank name as no Lectern", () => {
    lecternPreference.write("   ");
    expect(lecternPreference.read()).toBeNull();
  });
});
