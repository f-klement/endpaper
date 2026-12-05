import { CollectionAccess, type CollectionOut } from "../api/generated/model";

/**
 * The collections a picker offers for filing a copy: every one to an admin,
 * the open ones to anyone else, and `filedIn`, the one the copy stands in
 * now, so a picker still shows where it is.
 *
 * Filing into a reserved, approval or reading room collection is an admin's
 * at every door, refused on the server with a 403 (owner, Q266 of
 * ticket 824). This keeps a member from being offered a choice that answers
 * it; it is not the rule.
 */
export function fileableCollections(
  collections: readonly CollectionOut[],
  isAdmin: boolean,
  filedIn: number | null = null,
): CollectionOut[] {
  if (isAdmin) return [...collections];
  return collections.filter(
    (collection) =>
      collection.access === CollectionAccess.open || collection.id === filedIn,
  );
}
