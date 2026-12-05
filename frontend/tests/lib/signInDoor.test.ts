/** Tests for src/lib/signInDoor.ts: where a sign in from the landing goes on to. */

import { describe, expect, it } from "vitest";

import { DEVICE_PATH, afterSignIn, signInFrom } from "../../src/lib/signInDoor";

describe("afterSignIn", () => {
  it("returns to the page the reader was on", () => {
    expect(afterSignIn(signInFrom("/books/12?tab=loans"))).toBe(
      "/books/12?tab=loans",
    );
  });

  it("goes home when no page was carried", () => {
    expect(afterSignIn(null)).toBe("/");
    expect(afterSignIn({ from: 12 })).toBe("/");
  });

  it("goes home rather than back to the form or the doors", () => {
    expect(afterSignIn(signInFrom("/login?next=x"))).toBe("/");
    expect(afterSignIn(signInFrom(DEVICE_PATH))).toBe("/");
  });

  it("goes home for an address outside this app", () => {
    expect(afterSignIn(signInFrom("//elsewhere.example/"))).toBe("/");
    expect(afterSignIn(signInFrom("https://elsewhere.example/"))).toBe("/");
  });

  it("goes home for a backslash the browser reads as another origin", () => {
    expect(afterSignIn(signInFrom("/\\elsewhere.example/"))).toBe("/");
  });
});
