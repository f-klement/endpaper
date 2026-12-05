import type { PickupInboxCountsOut } from "../../api/generated/model";

/** The five things a member does to a pickup on the inbox. */
export type InboxVerb = "fetch" | "ready" | "notFound" | "cancel" | "putBack";

/**
 * A tab of the inbox: the three lists of pickups, and To fill (ticket 843),
 * the titles whose queue a copy in could serve. One per count the server sends.
 */
export type PageTab = keyof PickupInboxCountsOut;

/** The one tab that lists holds rather than pickups. */
export const TO_FILL = "to_fill" satisfies PageTab;
