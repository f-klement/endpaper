/**
 * Whether this browser is a joined scanning station, the code that joins one,
 * and what a station reports of itself.
 *
 * **The marker is not the credential.** The token is `api/mutator.ts`'s, like
 * every session's; the marker is what tells the shell to draw the station
 * rather than the app, and what lets it say the enrolment ended once the token
 * stops working, instead of offering a login form nobody at a shelf can use.
 * It holds the station's name and nothing secret.
 */

import { declarePreference } from "./preference";

/** The widest name a station may have, as the server's `STATION_LABEL_MAX` caps it. */
const MAX_LABEL_LENGTH = 60;

/** The station's name while this browser is one; null otherwise. */
export const stationPreference = declarePreference<string | null>("station", {
  decode: (raw) => raw.trim().slice(0, MAX_LABEL_LENGTH) || null,
  encode: (value) => value,
  fallback: () => null,
});

/** Where an admin's code points: the enrolment page, with the secret in the fragment. */
export const ENROL_PATH = "/enrol";

/**
 * The address an admin's code carries.
 *
 * **The secret goes in the fragment**, which a browser never sends: the camera
 * app that reads the code opens the address, and the only request carrying the
 * secret is the enrolment page's own.
 */
export function enrolmentAddress(origin: string, secret: string): string {
  return `${origin}${ENROL_PATH}#${secret}`;
}

/** The secret in an enrolment address's fragment, or null when it carries none. */
export function enrolmentSecret(hash: string): string | null {
  const secret = hash.replace(/^#/, "").trim();
  return secret === "" ? null : secret;
}

/** The widest browser name the server keeps, as `StationReport` caps it. */
const MAX_BROWSER_LENGTH = 80;

/** One entry of `navigator.userAgentData.brands`. */
export interface BrowserBrand {
  brand: string;
  version: string;
}

/**
 * The browser a station reports itself as, from `navigator.userAgentData`'s
 * brands, or null where the browser offers none. The brands list carries a
 * deliberately meaningless "Not A Brand" entry and the engine beside the
 * product, so the product is preferred over Chromium and the decoy dropped.
 */
export function browserBrand(
  brands: readonly BrowserBrand[] | undefined,
): string | null {
  const named = (brands ?? []).filter(
    ({ brand }) => !/not.?a.?brand/i.test(brand),
  );
  const chosen = named.find(({ brand }) => brand !== "Chromium") ?? named[0];
  if (chosen === undefined) return null;
  return `${chosen.brand} ${chosen.version}`.slice(0, MAX_BROWSER_LENGTH);
}

/** The widest gap between two keys a keyboard wedge types; a hand is slower. */
const WEDGE_GAP_MS = 50;
/** How many keys must arrive that fast before Enter for the run to be a wedge's. */
const WEDGE_MIN_KEYS = 4;

/** The keys typed fast so far: how many, when the last arrived, and whether Enter ended a wedge's run. */
export interface KeyRun {
  count: number;
  at: number;
  wedge: boolean;
}

/** No keys typed yet. */
export const NO_KEYS: KeyRun = {
  count: 0,
  at: Number.NEGATIVE_INFINITY,
  wedge: false,
};

/**
 * The run after `key` arrived at `at` milliseconds.
 *
 * **Evidence, not detection**: nothing tells a scanner from a very fast typist
 * but timing, so a run of keys closer together than any hand types, ended by
 * Enter, is reported as wedge input seen. A key that is not a character, Shift
 * among them, neither counts nor breaks the run, since a wedge sends Shift
 * before every capital.
 */
export function keyRun(run: KeyRun, key: string, at: number): KeyRun {
  const fast = at - run.at <= WEDGE_GAP_MS;
  if (key === "Enter")
    return { count: 0, at, wedge: fast && run.count >= WEDGE_MIN_KEYS };
  if (key.length !== 1) return { ...run, wedge: false };
  return { count: fast ? run.count + 1 : 1, at, wedge: false };
}
