import type { SignInDoor } from "../../lib/signInDoor";

/**
 * A door on the landing: a sign in form, or a device an admin joins. Only the
 * first kind is remembered (`lib/signInDoor.ts`); the second ends when the
 * admin's code is opened, which leaves the landing for the device's own screen.
 */
export type Door = SignInDoor | "station" | "lectern";

/** A door that an admin's code completes rather than a password. */
export type JoinedDoor = Exclude<Door, SignInDoor>;
