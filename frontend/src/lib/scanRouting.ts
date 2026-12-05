/**
 * Where a scan goes, by the job the screen is doing (ticket 26).
 *
 * The camera and a keyboard wedge both land in one handler per page, and that
 * handler asks this function what the code means here. Pure, so the table of
 * mode by code kind is tested without rendering anything.
 */
import { classify, existingNumber } from "./accession";
import type { MessageKey } from "../i18n";
import { parseIsbn } from "./isbn";

/** The job a scanning screen does. The URL carries it, never a setting. */
export type ScanMode = "acquire" | "circulate" | "maintain" | "stocktake";

/** Why a scan is refused before anything is sent. */
export type ScanRefusal = "label_in_acquisition" | "unreadable" | "card_here";

export type Destination =
  /** Acquisition: look the ISBN up in the catalogues. */
  | { to: "lookup"; isbn: string }
  /** Circulation: the desk resolves and words every code itself. */
  | { to: "desk"; scanned: string }
  /** Circulation: an issued library card, which the desk holds for a check out. */
  | { to: "card"; card: string }
  /** Maintenance: resolve to the copies the code names, and open the record. */
  | { to: "resolve"; scanned: string }
  /** Stocktake: one sighting on the shelf being checked. */
  | { to: "sighting"; code: string }
  | { to: "refused"; reason: ScanRefusal };

/**
 * What a scanned or typed `raw` string does in `mode`.
 *
 * **A label in acquisition is refused, never looked up**: it names a copy the
 * library already holds, and looking it up is how a copy gets catalogued
 * twice. The desk takes every other code as read, because the server's answer
 * to an unreadable one is worded there already; a card it takes apart, since a
 * wedge in the code field must not send a card as a copy.
 */
export function routeScan(mode: ScanMode, raw: string): Destination {
  const reading = classify(raw);
  if (mode === "circulate") return atTheDesk(raw, reading === "card");
  if (reading === "card") return { to: "refused", reason: "card_here" };
  // A code a copy may carry as its existing number may name one (ticket 830),
  // so maintenance and a stocktake ask the server; a misread label or ISBN
  // stays unreadable, and acquisition looks up ISBNs only.
  const existing = existingNumber(raw) !== null && mode !== "acquire";
  if (reading === "unreadable" && !existing)
    return { to: "refused", reason: "unreadable" };
  if (mode === "acquire") {
    if (reading === "accession")
      return { to: "refused", reason: "label_in_acquisition" };
    // `classify` read an ISBN, so the parser does too: it drops every
    // character `classify` drops, and hyphens besides.
    return { to: "lookup", isbn: parseIsbn(raw)! };
  }
  if (mode === "maintain") return { to: "resolve", scanned: raw };
  return { to: "sighting", code: raw };
}

/** The desk's destination: a card held apart, anything else as read. */
function atTheDesk(raw: string, isCard: boolean): Destination {
  return isCard
    ? { to: "card", card: raw.trim() }
    : { to: "desk", scanned: raw };
}

/**
 * How a screen words a refusal: a card as one, anything else as `unreadable`,
 * which a screen reading ISBNs alone words its own way. Acquisition words a
 * label its own way too, with a link to the copy.
 */
export function refusalText(
  reason: ScanRefusal,
  unreadable: MessageKey = "desk.refused.unreadable",
): MessageKey {
  return reason === "card_here" ? "desk.refused.cardHere" : unreadable;
}
