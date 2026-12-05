import type { Translate } from "../i18n";

/**
 * What a stocktake walk is called wherever it is listed: the location it
 * checks, else its collection's name marked as a collection, else a
 * collection no longer named: one since deleted, or one the server no longer
 * tells this reader of (ticket 824 phase 4). A walk of a location always
 * names it.
 *
 * **Marked, since a location and a collection may share a name**, which the
 * picker tells apart by its groups and a heading or a table could not.
 */
export function shelfWalked(
  location: string | null | undefined,
  collection: string | null | undefined,
  t: Translate,
): string {
  if (location != null) return location;
  return collection != null
    ? t("stocktake.collectionNamed", { name: collection })
    : t("stocktake.unnamedCollection");
}
