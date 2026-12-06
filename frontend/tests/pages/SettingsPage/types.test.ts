/**
 * Tests for src/pages/SettingsPage/types.ts.
 *
 * The table two files are written against: the index page draws it, and
 * `app/routes.tsx` mounts a component at each of its paths. Nothing in the type
 * system connects those two, so a route added to one and not the other is a
 * link to the 404 page, or a screen nothing reaches. That is what this file
 * checks, by reading the route table's source rather than by trusting it.
 */

import { describe, expect, it } from "vitest";

import { SETTINGS_ROUTES } from "../../../src/pages/SettingsPage/types";
import { en } from "../../../src/i18n/en";
import { sourceText } from "../../sourceModules";

/** The route table's own source, for the counts its comment states. */
const TYPES_SOURCE = sourceText("pages/SettingsPage/types.ts");

/** The number words the comment is allowed to use, up to a size nobody wants. */
/** Sentence case, for a count that opens a sentence in that comment. */
function capitalised(word: string): string {
  return word.charAt(0).toUpperCase() + word.slice(1);
}

const WORDS = [
  "zero",
  "one",
  "two",
  "three",
  "four",
  "five",
  "six",
  "seven",
  "eight",
  "nine",
  "ten",
  "eleven",
  "twelve",
];

/**
 * The routing table, as source.
 *
 * **Named rather than taken as the first value of a one file glob**, which
 * is what both reads here used to be: that answers the empty string when the
 * module is renamed, and an empty string satisfies every rule below.
 */
const ROUTES_SOURCE = sourceText("app/routes.tsx");

describe("SETTINGS_ROUTES", () => {
  it("is the eleven the owner settled on, Messages after Devices", () => {
    // Settled 2026-08-27: definitely fewer and larger groupings, and About its
    // own. Asserted whole, so moving a group is a deliberate edit to this list.
    // "Your account" arrived with `users.email` (issue #80): the member's own
    // address fits none of the six, Appearance being what the app looks like
    // and Data and accounts being admin only.
    expect(SETTINGS_ROUTES.map((route) => route.path)).toEqual([
      "/settings/appearance",
      "/settings/account",
      "/settings/catalogue",
      "/settings/library",
      "/settings/public",
      "/settings/welcome",
      "/settings/lending",
      "/settings/data",
      "/settings/devices",
      "/settings/mail",
      "/settings/about",
    ]);
  });

  it("names a message key that exists, twice per route", () => {
    // `MessageKey` already makes a typo a compile error. What it cannot catch
    // is a key deleted from the catalogue while the table still names it,
    // because `en` is the type's own source.
    for (const route of SETTINGS_ROUTES) {
      expect(en[route.title]).toBeTruthy();
      expect(en[route.summary]).toBeTruthy();
    }
  });

  it("has a route mounted at every path it lists", () => {
    // Read from the router's source, because the alternative is rendering the
    // whole app six times to find out that one link goes to the 404 page.
    expect(ROUTES_SOURCE).not.toBe("");
    for (const route of SETTINGS_ROUTES) {
      expect(ROUTES_SOURCE).toContain(`path="${route.path}"`);
    }
  });

  it("marks exactly the seven routes whose whole body is admin only", () => {
    // `CatalogueSettingsPage`, `PublicCatalogueSettingsPage`,
    // `WelcomeSettingsPage`, `LendingSettingsPage`, `DataSettingsPage`, `DevicesSettingsPage` and `MailTextsSettingsPage` render everything they have
    // inside `AdminSettings`, or draw its 403 sentence themselves, so a member who follows one of those links gets a
    // sentence and nothing else. The other four hold something for every member: Appearance has the per device
    // language, Your account is the member's own address, Your library is open
    // to any member by design, and About is the same screen for everybody.
    //
    // Asserted whole, because the failure this prevents is silent: a route
    // that becomes admin only without gaining the flag is a dead end the index
    // advertises with a sentence promising content.
    expect(
      SETTINGS_ROUTES.filter((route) => route.adminOnly).map(
        (route) => route.path,
      ),
    ).toEqual([
      "/settings/catalogue",
      "/settings/public",
      "/settings/welcome",
      "/settings/lending",
      "/settings/data",
      "/settings/devices",
      "/settings/mail",
    ]);
  });

  it("marks exactly the welcome screen as offered in library mode only", () => {
    // It sets up the Lectern, which only a library has, and its endpoints
    // answer 404 in a household. Asserted whole, so a second library only
    // route is a deliberate edit here.
    expect(
      SETTINGS_ROUTES.filter((route) => route.libraryOnly).map(
        (route) => route.path,
      ),
    ).toEqual(["/settings/welcome"]);
  });

  it("states its own size correctly in its own comment", () => {
    // Three sentences in that comment carry a count, and two of them were
    // stale within one evening: two changes each added a route and each
    // corrected a different one. A number written in prose does not recount
    // itself, so this recounts it.
    expect(TYPES_SOURCE).not.toBe("");
    const total = WORDS[SETTINGS_ROUTES.length] ?? "";
    const admin =
      WORDS[SETTINGS_ROUTES.filter((r) => r.adminOnly).length] ?? "";
    // A count past the end of WORDS would make every assertion below search
    // for the empty string, which every source contains.
    expect(total).not.toBe("");
    expect(admin).not.toBe("");

    expect(TYPES_SOURCE).toContain(`The ${total} settings routes, as data.`);
    expect(TYPES_SOURCE).toContain(
      `**${capitalised(admin)} routes hold nothing for a member who is not an admin**`,
    );
    expect(TYPES_SOURCE).toContain(`${total} links with no such mark`);
    expect(TYPES_SOURCE).toContain(`would turn one refusal into ${admin}`);
  });

  it("gives every route its own path and its own icon", () => {
    // Two entries sharing a path is a link that lands somewhere else; two
    // sharing an icon is an index a reader cannot scan by shape.
    const paths = SETTINGS_ROUTES.map((route) => route.path);
    const icons = SETTINGS_ROUTES.map((route) => route.icon);

    expect(new Set(paths).size).toBe(paths.length);
    expect(new Set(icons).size).toBe(icons.length);
  });
});
