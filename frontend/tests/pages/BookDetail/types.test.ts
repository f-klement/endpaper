/** Tests for src/pages/BookDetail/types.ts. */

import { describe, expect, it } from "vitest";

import { BookFormat } from "../../../src/api/generated/model";
import { NO_PRESET } from "../../../src/lib/carryOver";
import {
  COPIES_AT_ONCE_MAX,
  copyFromPreset,
  isRequestedNotLent,
} from "../../../src/pages/BookDetail/types";
import {
  operationById,
  parametersOf,
  statedBound,
  type SchemaNode,
} from "../../committedSchema";

describe("which copies are asked for rather than lent", () => {
  it("matches the server's rule for every format, with and without a file", () => {
    // The same table as backend/tests/test_lending.py walks for
    // `lending.is_requested_not_lent`: a change to one side reddens its own
    // test, and the table here is what that change has to be held against.
    const requested = Object.values(BookFormat).flatMap((format) =>
      [false, true]
        .filter((hasFile) => isRequestedNotLent(format, hasFile))
        .map((hasFile) => `${format}:${hasFile}`),
    );
    expect(requested).toEqual(["ebook:false", "ebook:true", "audiobook:true"]);
  });
});

describe("adding several copies", () => {
  it("offers exactly as many as the endpoint takes at once", () => {
    const { operation } = operationById("add_copy");
    const count = parametersOf(operation).find(
      (parameter) => parameter["name"] === "count",
    );

    expect(COPIES_AT_ONCE_MAX).toBe(
      statedBound(
        count?.["schema"] as SchemaNode | undefined,
        "maximum",
        "count",
      ),
    );
  });

  it("sends a blank preset as nulls, never as empty strings", () => {
    const sent = Object.values(copyFromPreset(NO_PRESET));

    expect(sent.filter((value) => value !== null)).toEqual([]);
  });
});
