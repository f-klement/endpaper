/** Tests for src/lib/classificationLabels. */

import { describe, expect, it } from "vitest";

import { HeadingKind } from "../../src/api/generated/model";
import {
  KIND_LABEL,
  classLine,
  copyCallNumbers,
  headingKind,
  headingText,
  schemeLabel,
} from "../../src/lib/classificationLabels";

describe("what a heading reads as", () => {
  it("shows the caption where the record carried one", () => {
    // The GND case, and the reason the fallback is this way round: `number` is
    // an authority id and the caption is what a person reads.
    expect(headingText({ number: "4203576-4", label: "Schatz" })).toBe(
      "Schatz",
    );
  });

  it("shows the identifier where the record carried no caption", () => {
    // Every MARC 082: the field holds the notation and the printed schedule
    // holds the words, so there is nothing else to show.
    expect(headingText({ number: "155.9042", label: null })).toBe("155.9042");
  });

  it("shows the identifier where the caption is absent rather than null", () => {
    expect(headingText({ number: "Stress management" })).toBe(
      "Stress management",
    );
  });
});

describe("what a heading asserts", () => {
  it("reads a heading no record ever declared for as a subject", () => {
    // The client's half of `classifications.kind_of`. The API sends null for
    // every row written before the column existed.
    expect(headingKind(null)).toBe(HeadingKind.subject);
    expect(headingKind(undefined)).toBe(HeadingKind.subject);
  });

  it("leaves a declared kind alone", () => {
    expect(headingKind(HeadingKind.carrier)).toBe(HeadingKind.carrier);
  });

  it("says nothing about a subject and names the other two", () => {
    // Marking every subject would put a word on almost every chip to
    // distinguish it from almost nothing.
    expect(KIND_LABEL[HeadingKind.subject]).toBeNull();
    expect(KIND_LABEL[HeadingKind.content]).toBe("classification.kind.content");
    expect(KIND_LABEL[HeadingKind.carrier]).toBe("classification.kind.carrier");
  });
});

/** A translator that shows which key it was asked for. */
function t(key: string): string {
  return `translated ${key}`;
}

describe("what a heading's scheme is called", () => {
  it("translates a built in scheme", () => {
    expect(schemeLabel("ddc", t)).toBe("translated classification.scheme.ddc");
  });

  it("shows a library's own scheme by its code, in capitals", () => {
    expect(schemeLabel("rvk", t)).toBe("RVK");
  });

  it("shows a library's own scheme named for an object's own property by its code", () => {
    expect(schemeLabel("constructor", t)).toBe("CONSTRUCTOR");
  });
});

describe("a held copy's call number", () => {
  it("leads its own number with its shelf's prefix", () => {
    expect(copyCallNumbers([{ prefix: "REF", number: "920 SMI" }])).toEqual([
      "REF 920 SMI",
    ]);
  });

  it("leads the title's class numbers where the copy has no own number", () => {
    expect(
      copyCallNumbers([{ prefix: "REF", number: null }], "DDC 920"),
    ).toEqual(["REF DDC 920"]);
  });

  it("is the own number alone on a shelf with no prefix", () => {
    expect(
      copyCallNumbers([{ prefix: null, number: "920 SMI" }], "DDC 920"),
    ).toEqual(["920 SMI"]);
  });
});

describe("a title's class line", () => {
  it("names each shelf scheme's number and leaves out a subject heading", () => {
    expect(
      classLine(
        [
          { scheme: "ddc", number: "920" },
          { scheme: "gnd", number: "4203576-4" },
          { scheme: "lcc", number: "CT104" },
        ],
        t,
      ),
    ).toBe(
      "translated classification.scheme.ddc 920 · translated classification.scheme.lcc CT104",
    );
  });
});
