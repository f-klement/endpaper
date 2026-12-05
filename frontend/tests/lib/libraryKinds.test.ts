/**
 * @vitest-environment node
 *
 * Tests for src/lib/libraryKinds.ts: what each kind of library presets, and
 * the one write each Done sends.
 */

import { describe, expect, it } from "vitest";

import { Locale } from "../../src/api/generated/model";
import {
  householdUpdate,
  libraryUpdate,
  presetOf,
  publishes,
  storedOptions,
} from "../../src/lib/libraryKinds";

describe("libraryUpdate over a kind's preset", () => {
  it.each([
    [
      "public",
      {
        library_mode: true,
        public_catalogue_enabled: true,
        public_availability_enabled: true,
        public_catalogue_indexing_enabled: false,
        overdue_patron_mail_enabled: true,
      },
    ],
    [
      "school",
      {
        library_mode: true,
        public_catalogue_enabled: false,
        public_availability_enabled: false,
        public_catalogue_indexing_enabled: false,
        overdue_patron_mail_enabled: true,
      },
    ],
    [
      "archive",
      {
        library_mode: true,
        public_catalogue_enabled: false,
        public_availability_enabled: false,
        public_catalogue_indexing_enabled: false,
        overdue_patron_mail_enabled: false,
      },
    ],
    [
      "private",
      {
        library_mode: true,
        public_catalogue_enabled: false,
        public_availability_enabled: false,
        public_catalogue_indexing_enabled: false,
        overdue_patron_mail_enabled: true,
      },
    ],
  ] as const)("writes exactly the %s preset", (kind, expected) => {
    expect(libraryUpdate(presetOf(kind))).toEqual(expected);
  });

  it("hands out a copy, so a changed switch leaves the preset as it was", () => {
    const changed = presetOf("public");
    changed.public_catalogue_enabled = false;

    expect(presetOf("public").public_catalogue_enabled).toBe(true);
  });
});

describe("householdUpdate", () => {
  it("writes library mode off and nothing else", () => {
    expect(householdUpdate()).toEqual({ library_mode: false });
  });
});

describe("publishes", () => {
  it("is true only for a library with the catalogue online", () => {
    expect(
      [
        libraryUpdate(presetOf("public")),
        libraryUpdate(presetOf("school")),
        householdUpdate(),
      ].map(publishes),
    ).toEqual([true, false, false]);
  });
});

describe("storedOptions", () => {
  it("reads every switch as stored, an absent one as off", () => {
    expect(
      storedOptions({
        default_locale: Locale.en,
        goodreads_lookup_enabled: true,
        google_books_api_key_preview: "",
        google_books_enabled: false,
        has_google_books_api_key: false,
        public_catalogue_enabled: true,
        overdue_patron_mail_enabled: true,
      }),
    ).toEqual({
      public_catalogue_enabled: true,
      public_availability_enabled: false,
      public_catalogue_indexing_enabled: false,
      overdue_patron_mail_enabled: true,
    });
  });
});
