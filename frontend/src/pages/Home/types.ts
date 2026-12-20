import { DEFAULT_FILTERS } from "../../lib/bookFilters";
import type { BookFilters } from "../../lib/bookFilters";
import {
  BookOrigin,
  BookSort,
  LabelKind,
  LendingWillingness,
  OwnershipStatus,
  ReadStatus,
} from "../../api/generated/model";
import type { BookFormat } from "../../api/generated/model";
import type { MessageKey } from "../../i18n";
import type { LibraryView } from "../../lib/libraryView";
import {
  FORMAT_LABELS,
  FORMAT_ORDER,
  STATUS_LABELS,
  STATUS_ORDER,
} from "../types";

// `BookFilters` and `DEFAULT_FILTERS` live in `lib/bookFilters.ts` and are
// re-exported here. The shape moved because nothing in it is view state: the
// wire test asserts every field becomes a query parameter and its client-only
// allowlist is empty. Re-exported rather than updated at every import, so the
// consumers on this page did not have to move with it.
export type { BookFilters } from "../../lib/bookFilters";
export { DEFAULT_FILTERS } from "../../lib/bookFilters";

/**
 * The wishlist is not a fourth status, it is a saved view.
 *
 * "We want this and do not have it" is already expressible: want to read, plus
 * not owned. Adding a status for it would put the same fact in two places and
 * let them disagree.
 */
export const WISHLIST_FILTERS: BookFilters = {
  ...DEFAULT_FILTERS,
  status: ReadStatus.want_to_read,
  ownership: OwnershipStatus.not_owned,
};

/**
 * Whether the current view is the wishlist.
 *
 * A saved view is still a place as far as the reader is concerned. Without
 * this the wishlist was a page headed "Library" whose empty state suggested
 * scanning a barcode, which is the opposite of what an empty wishlist means:
 * nothing is missing, not nothing is here.
 *
 * Compares only the two fields that define it, so adding a search term or a
 * tag while browsing the wishlist keeps you on the wishlist.
 */
export function isWishlist(filters: BookFilters): boolean {
  return (
    filters.status === WISHLIST_FILTERS.status &&
    filters.ownership === WISHLIST_FILTERS.ownership
  );
}

/**
 * **Built from `pages/types.ts` rather than written out again**, for the reason
 * `FORMAT_FILTERS` below is, and with one more: the five written here were a
 * copy of `STATUS_LABELS`, which is exhaustive by type, in a list that was not,
 * so a status added to the backend enum reached the card and the table by the
 * type and reached this strip only if somebody remembered. `STATUS_ORDER` keeps
 * the order the strip renders; `All` leads it, being the absence of a filter
 * rather than a member of the set.
 */
export const STATUS_FILTERS: { label: MessageKey; value: ReadStatus | null }[] =
  [
    { label: "status.all", value: null },
    ...STATUS_ORDER.map((value) => ({ label: STATUS_LABELS[value], value })),
  ];

/**
 * Covers, metadata, or dense rows.
 *
 * Whole words rather than icons: a grid glyph, a table glyph and a list glyph
 * are near enough identical at 16 pixels that the label is what actually says
 * which is which.
 *
 * The strip they sit in scrolls (`overflow-x-auto` in `BookFilters`) and
 * already overflows a phone before this group: six status pills plus the sort
 * select is roughly 850px against a 390px viewport. So the third button costs
 * about 48px of a strip that was already scrolling, rather than being the thing
 * that breaks it.
 */
export const VIEW_OPTIONS: { label: MessageKey; value: LibraryView }[] = [
  { label: "library.viewGrid", value: "grid" },
  { label: "library.viewList", value: "list" },
  { label: "library.viewTable", value: "table" },
];

export const OWNERSHIP_FILTERS: {
  label: MessageKey;
  value: OwnershipStatus | null;
}[] = [
  { label: "ownership.filterAll", value: null },
  { label: "ownership.owned", value: OwnershipStatus.owned },
  { label: "ownership.unknown", value: OwnershipStatus.unknown },
  { label: "ownership.not_owned", value: OwnershipStatus.not_owned },
  { label: "ownership.withdrawn", value: OwnershipStatus.withdrawn },
];

/**
 * The pill for a vendor record set's Books, after the others and in library
 * mode only, where sets exist. Home leaves those Books out unless the admin
 * lists them (owner Q383), so this pill is the member's one way to them, and
 * the record sets page's hint promises it.
 */
export const LICENSED_FILTER = {
  label: "ownership.licensed",
  value: OwnershipStatus.licensed,
} as const satisfies { label: MessageKey; value: OwnershipStatus };

/**
 * **Built from `pages/types.ts` rather than written out again.** The filter
 * offering a different set of formats from the editor is a library a member
 * can file a book into and then not find, and a hand written copy is how that
 * happens: a value added to the enum reaches the editor by the type and
 * reaches a list like this only if somebody remembered.
 */
export const FORMAT_FILTERS: {
  label: MessageKey;
  value: BookFormat | null;
}[] = [
  { label: "format.filterAll", value: null },
  ...FORMAT_ORDER.map((value) => ({ label: FORMAT_LABELS[value], value })),
];

export const LENDING_FILTERS: {
  label: MessageKey;
  value: LendingWillingness | null;
}[] = [
  { label: "lending.filterAll", value: null },
  { label: "lending.happy", value: LendingWillingness.happy },
  { label: "lending.in_use", value: LendingWillingness.in_use },
  { label: "lending.never", value: LendingWillingness.never },
];

/**
 * Copies still waiting for a label of one kind. Offered in every mode, as the
 * print dialog is.
 */
export const NO_LABEL_FILTERS: {
  label: MessageKey;
  value: LabelKind | null;
}[] = [
  { label: "labels.filterAll", value: null },
  { label: "labels.filterNoSpine", value: LabelKind.spine },
  { label: "labels.filterNoItem", value: LabelKind.item },
];

/** Drawn in library mode only, where a harvest can have created a book. */
export const ORIGIN_FILTERS: {
  label: MessageKey;
  value: BookOrigin | null;
}[] = [
  { label: "library.originAll", value: null },
  { label: "library.originHarvested", value: BookOrigin.harvested },
  { label: "library.originAdded", value: BookOrigin.added },
];

export const SORT_OPTIONS: { label: MessageKey; value: BookSort }[] = [
  { label: "sort.title_asc", value: BookSort.title_asc },
  { label: "sort.title_desc", value: BookSort.title_desc },
  { label: "sort.author", value: BookSort.author },
  { label: "sort.year_desc", value: BookSort.year_desc },
  { label: "sort.year_asc", value: BookSort.year_asc },
  { label: "sort.newest", value: BookSort.newest },
  { label: "sort.ddc", value: BookSort.ddc },
  // **The scheme's own label rather than a second spelling of it.**
  // `lib/classificationLabels.ts` argues that one table naming a scheme is
  // what stops three copies drifting, and a sort named after a scheme would be
  // a fourth. `sort.ddc` above predates that table and renaming a string a
  // reader already knows is not this ticket's.
  { label: "classification.scheme.lcc", value: BookSort.lcc },
  { label: "sort.series", value: BookSort.series },
];

/**
 * Every field but `sort`, which changes the order and not the set.
 *
 * Read off `DEFAULT_FILTERS` rather than written out, so a new filter
 * counts as narrowing by existing, the way `sanitiseFilters` covers it.
 */
const NARROWING_FIELDS = (
  Object.keys(DEFAULT_FILTERS) as (keyof BookFilters)[]
).filter((field) => field !== "sort");

/** True when the grid is showing a narrowed view rather than everything. */
export function hasActiveFilters(filters: BookFilters): boolean {
  return NARROWING_FIELDS.some((field) =>
    field === "collection"
      ? sendsCollection(filters.collection)
      : narrows(filters[field]),
  );
}

/**
 * Whether `toParams` sends this collection: a numeric id, zero included, or
 * `"unfiled"`. Stored text that is neither is not sent, so it narrows nothing.
 */
function sendsCollection(collection: BookFilters["collection"]): boolean {
  return typeof collection === "number" || collection === "unfiled";
}

/**
 * Whether one field's value narrows the view: a text field when it holds
 * something, a list when it holds anything.
 *
 * `collection` is asked by its caller instead, because its id narrows even at
 * zero. **A number elsewhere does not narrow**: `sanitiseFilters` lets one into
 * any field whose default is null, and `toParams` sends those fields only when
 * truthy, so counting a stored `series: 0` here would call an unfiltered
 * request filtered.
 */
function narrows(value: BookFilters[keyof BookFilters]): boolean {
  if (Array.isArray(value)) return value.length > 0;
  return Boolean(value);
}
