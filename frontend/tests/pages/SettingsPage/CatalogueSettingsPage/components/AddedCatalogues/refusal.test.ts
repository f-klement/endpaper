/**
 * Tests for src/pages/SettingsPage/CatalogueSettingsPage/components/AddedCatalogues/refusal.ts.
 *
 * A refused request is always worded here, by its code where `added.Refusal`
 * names it; any other error is handed back as it came.
 *
 * @vitest-environment node
 */

import { expect, it } from "vitest";

import { ApiError } from "../../../../../../src/api/mutator";
import { en } from "../../../../../../src/i18n/en";
import type { MessageKey } from "../../../../../../src/i18n/en";
import { inReadersWords } from "../../../../../../src/pages/SettingsPage/CatalogueSettingsPage/components/AddedCatalogues/refusal";

const t = (key: MessageKey, params?: Record<string, string | number>) =>
  en[key].replace(/\{(\w+)\}/g, (_, name: string) => String(params?.[name]));

it("words a code named by no refusal generically, even one an object inherits", () => {
  const error = new ApiError("Odd.", 400, undefined, "constructor");

  expect((inReadersWords(error, t) as Error).message).toBe(
    en["catalogues.added.refused.other"],
  );
});

it("hands back an error that is not a refusal", () => {
  const error = new ApiError("Broken.", 500);

  expect(inReadersWords(error, t)).toBe(error);
});

it("rewords a code a refusal names", () => {
  const error = new ApiError("Nobody.", 400, undefined, "unresolvable");

  expect((inReadersWords(error, t) as Error).message).toBe(
    en["catalogues.added.refused.unresolvable"],
  );
});
