import { BookFormat, type CopyCreate } from "../../api/generated/model";
import type { DeliveryPreset } from "../../lib/carryOver";

/**
 * Whether a copy is asked for rather than lent: an ebook always, an audiobook
 * only when it carries a digital reference, since the CSV import files an
 * audio CD under that format.
 *
 * The backend's `lending.is_requested_not_lent` is the rule and refuses a loan
 * on such a copy; this mirrors it so the page offers the request instead of a
 * lend button the server would refuse. Both sides have a test walking every
 * format through it, which is what holds the two together.
 */
export function isRequestedNotLent(
  format: BookFormat | null | undefined,
  hasFile: boolean,
): boolean {
  if (format === BookFormat.ebook) return true;
  return format === BookFormat.audiobook && hasFile;
}

/**
 * The most copies one press adds: the `count` bound of
 * `POST /api/books/{id}/copies`. `tests/pages/BookDetail/types.test.ts` reads
 * it back from `openapi.json`, so the two cannot drift.
 */
export const COPIES_AT_ONCE_MAX = 100;

/**
 * The delivery preset as the copy endpoint takes it. A blank is `null` rather
 * than `""`, because the column is nullable and a blank string is a value.
 */
export function copyFromPreset(preset: DeliveryPreset): CopyCreate {
  return {
    collection_id: preset.collectionId,
    purchase_source: preset.purchaseSource || null,
    purchase_price_minor: preset.priceMinor,
    purchase_currency: preset.currency || null,
    purchased_at: preset.purchasedAt || null,
  };
}
