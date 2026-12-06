/**
 * Whether this browser is a joined Lectern, the catalogue terminal visitors
 * use, and the addresses it lives at.
 *
 * **The marker is not the credential.** The Lectern's token is
 * `api/mutator.ts`'s, under its own key; the marker tells the shell to draw
 * the Lectern on every path, so a visitor never reaches the login form, and
 * lets the screen say the pass ended once the token stops working. It holds
 * the Lectern's name and nothing secret.
 */

import { declarePreference } from "./preference";

/** The widest name a Lectern may have, as the server's `STATION_LABEL_MAX` caps it. */
const MAX_LABEL_LENGTH = 60;

/** The Lectern's name while this browser is one; null otherwise. */
export const lecternPreference = declarePreference<string | null>("lectern", {
  decode: (raw) => raw.trim().slice(0, MAX_LABEL_LENGTH) || null,
  encode: (value) => value,
  fallback: () => null,
});

/** Where the Lectern's screen lives, and the only paths its token is sent from. */
export const VISIT_PATH = "/visit";

/** Where an admin's Lectern code points, with the secret in the fragment. */
export const VISIT_ENROL_PATH = `${VISIT_PATH}/enrol`;

/**
 * How long the Lectern waits without a touch or a key before it clears itself
 * for the next visitor. One constant until the admin's setting (1 to 10
 * minutes) arrives with the welcome screen.
 */
export const IDLE_RESET_MS = 120_000;

/**
 * A patron signed in at a Lectern (826 phase 5): untouched this long, the
 * panel asks "Still there?"; unanswered `STILL_THERE_MS` more, it signs out.
 * **The two together stay inside `IDLE_RESET_MS`**, so the patron is signed
 * out before the Lectern clears itself for the next visitor.
 */
export const LECTERN_PATRON_IDLE_MS = 90_000;
export const STILL_THERE_MS = 15_000;

/** A session at a Lectern ends this long after the sign in, however used: the server's `LECTERN_CAP`. */
export const LECTERN_PATRON_CAP_MS = 15 * 60_000;

/**
 * How often a Lectern asks for the legal pages again after the read failed. The
 * read shares the public catalogue's ration with every phone in the building,
 * so one refusal is likely on a busy day, and a Lectern never remounts.
 */
export const LEGAL_ASKED_AGAIN_MS = 60_000;

/** Whether a path is the Lectern's: `/visit` or anything under it. */
export function isVisitPath(pathname: string): boolean {
  return pathname === VISIT_PATH || pathname.startsWith(`${VISIT_PATH}/`);
}

/**
 * The address an admin's Lectern code carries.
 *
 * **The secret goes in the fragment**, which a browser never sends, as a
 * station's code does (`lib/station.ts`).
 */
export function lecternEnrolmentAddress(
  origin: string,
  secret: string,
): string {
  return `${origin}${VISIT_ENROL_PATH}#${secret}`;
}
