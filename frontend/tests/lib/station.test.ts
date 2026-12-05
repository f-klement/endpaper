/** Tests for src/lib/station.ts: the station marker, the enrolment address, and what a station reports. */

import { describe, expect, it } from "vitest";

import {
  browserBrand,
  enrolmentAddress,
  enrolmentSecret,
  keyRun,
  NO_KEYS,
  stationPreference,
  type KeyRun,
} from "../../src/lib/station";

describe("the enrolment address", () => {
  it("carries the secret in the fragment, which a browser never sends", () => {
    const address = new URL(enrolmentAddress("https://lib.example", "s3cret"));
    expect(address.pathname).toBe("/enrol");
    expect(address.hash).toBe("#s3cret");
    expect(address.search).toBe("");
  });

  it("reads the secret back out of the fragment", () => {
    expect(enrolmentSecret("#s3cret")).toBe("s3cret");
  });

  it("reads an empty fragment as no code", () => {
    expect(enrolmentSecret("")).toBeNull();
    expect(enrolmentSecret("#")).toBeNull();
  });
});

describe("the station marker", () => {
  it("is absent on a browser that never joined", () => {
    expect(stationPreference.read()).toBeNull();
  });

  it("keeps the station's name until it is cleared", () => {
    stationPreference.write("Shelf phone");
    expect(stationPreference.read()).toBe("Shelf phone");
    stationPreference.write(null);
    expect(stationPreference.read()).toBeNull();
  });
});

describe("the browser a station reports", () => {
  it("names the product rather than its engine or the decoy brand", () => {
    expect(
      browserBrand([
        { brand: "Not)A;Brand", version: "99" },
        { brand: "Chromium", version: "142" },
        { brand: "Google Chrome", version: "142" },
      ]),
    ).toBe("Google Chrome 142");
  });

  it("names Chromium where it is the only brand", () => {
    expect(browserBrand([{ brand: "Chromium", version: "142" }])).toBe(
      "Chromium 142",
    );
  });

  it("names nothing where the browser offers no brands", () => {
    expect(browserBrand(undefined)).toBeNull();
  });
});

/** The run after each key in `keys`, typed `gap` milliseconds apart. */
function typed(keys: string[], gap: number): KeyRun {
  return keys.reduce(
    (run, key, index) => keyRun(run, key, 1000 + index * gap),
    NO_KEYS,
  );
}

describe("wedge input", () => {
  const CODE = ["9", "7", "8", "3", "1", "Enter"];

  it("is seen when a code arrives faster than a hand types it, ended by Enter", () => {
    expect(typed(CODE, 10).wedge).toBe(true);
  });

  it("is not seen when the same code is typed at a hand's pace", () => {
    expect(typed(CODE, 150).wedge).toBe(false);
  });

  it("is not seen for Enter after too few keys", () => {
    expect(typed(["1", "2", "Enter"], 10).wedge).toBe(false);
  });

  it("lets Shift pass without breaking the run", () => {
    expect(typed(["A", "Shift", "B", "C", "D", "Enter"], 10).wedge).toBe(true);
  });
});
