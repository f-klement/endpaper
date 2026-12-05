/**
 * Which sign in form a library's device landing opens on, remembered per
 * browser.
 *
 * **A convenience, never a permission.** The door decides which form is drawn
 * first and nothing else: no request reads it, no header carries it, and the
 * account signed in through it is the same account either way. Losing it, in
 * a private window or by clearing storage, costs one more tap on the landing.
 *
 * Only a sign in door is remembered. A station or a Lectern keeps its own
 * marker beside its token (`lib/station.ts`, `lib/visit.ts`), and a device on
 * its way to becoming one is not a choice worth restoring: the admin's code
 * ends the landing for it.
 *
 * Beside it, the way into the landing on purpose, `DEVICE_PATH`, and
 * where a sign in from it goes on to.
 */

import { declarePreference } from "./preference";

/**
 * The sign in doors a browser may come back to. A value this version does not
 * draw decodes as none, so a door stored by a later version opens the landing
 * rather than a form that is not there.
 */
export type SignInDoor = "staff";

const SIGN_IN_DOORS: readonly SignInDoor[] = ["staff"];

function isSignInDoor(raw: string): raw is SignInDoor {
  return (SIGN_IN_DOORS as readonly string[]).includes(raw);
}

/** The door this browser last signed in through; null for the landing. */
export const signInDoorPreference = declarePreference<SignInDoor | null>(
  "signInDoor",
  {
    decode: (raw) => (isSignInDoor(raw) ? raw : null),
    encode: (value) => value,
    fallback: () => null,
  },
);

/**
 * Where a signed out browser on a library opens the doors on purpose: the
 * public catalogue's "Set up this device" leads here, since a published
 * library draws the catalogue on every other path.
 */
export const DEVICE_PATH = "/device";

/** The router state a link to `/login` carries: the page to come back to. */
export interface SignInFrom {
  from: string;
}

export function signInFrom(path: string): SignInFrom {
  return { from: path };
}

/**
 * Where a sign in on `/login` or `/device` goes on to: the page the reader was
 * on, or home. **Never the page it happened on**: signed in, `/login` is the
 * switch account form and `/device` is no route, so staying put draws the form
 * again over the session that just began, or a 404.
 *
 * The state is the router's, written by this app's own links, but it outlives a
 * reload in `history.state`, so anything but a path inside this app is refused:
 * `//host` is another origin to the browser, and so is `/\host`, because the URL
 * parser reads a backslash as a slash. `replaceState` throws on either after the
 * sign in has run, which would leave the reader on the switch account form.
 */
export function afterSignIn(state: unknown): string {
  const from = (state as Partial<SignInFrom> | null)?.from;
  if (typeof from !== "string") return "/";
  if (!from.startsWith("/") || from.startsWith("//") || from.includes("\\"))
    return "/";
  const path = from.split(/[?#]/)[0];
  return path === "/login" || path === DEVICE_PATH ? "/" : from;
}
