/**
 * Tests for src/pages/refusals.ts.
 *
 * @vitest-environment node
 */

import { expect, it } from "vitest";

import { ApiError } from "../../src/api/mutator";
import { en, type MessageKey } from "../../src/i18n/en";
import { COPY_ON_LOAN, inReadersWords } from "../../src/pages/refusals";

const t = (key: MessageKey) => en[key];

const REFUSALS: Record<string, MessageKey> = {
  [COPY_ON_LOAN]: "duplicates.refused.onLoan",
};

it("words a refusal the page names in the reader's sentence", () => {
  const error = new ApiError("English.", 409, undefined, COPY_ON_LOAN);

  expect((inReadersWords(error, t, REFUSALS) as Error).message).toBe(
    en["duplicates.refused.onLoan"],
  );
});

it("hands back a refusal whose code names only what an object inherits", () => {
  const error = new ApiError("Odd.", 409, undefined, "constructor");

  expect(inReadersWords(error, t, REFUSALS)).toBe(error);
});

it("hands back an error that carries no code", () => {
  const error = new ApiError("Broken.", 500);

  expect(inReadersWords(error, t, REFUSALS)).toBe(error);
});
