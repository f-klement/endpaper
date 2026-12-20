import type { ReactNode } from "react";

import type {
  ClassificationFacets,
  CollectionOut,
  LocationOut,
  TagOut,
} from "../../../api/generated/model";
import { useTranslation, type MessageKey } from "../../../i18n";
import { toggledFilter } from "../../../lib/bookFilters";
import type { RememberedPerScope } from "../../../app/hooks";
import type { CatalogueMode } from "../../../lib/catalogueMode";
import type { LibraryView } from "../../../lib/libraryView";
import { TagPicker } from "../../components";
import ClassificationPicker from "./ClassificationPicker";
import type { BookFilters as Filters } from "../types";
import {
  FORMAT_FILTERS,
  LICENSED_FILTER,
  LENDING_FILTERS,
  NO_LABEL_FILTERS,
  ORIGIN_FILTERS,
  OWNERSHIP_FILTERS,
  SORT_OPTIONS,
  STATUS_FILTERS,
  VIEW_OPTIONS,
} from "../types";
import { Icon, type IconName } from "../../../components";

interface BookFiltersProps {
  filters: Filters;
  tags: TagOut[];
  showTagPanel: boolean;
  onToggleTagPanel: () => void;
  /**
   * Change one or more filters. One callback, not one per field.
   *
   * Every control here reports the patch it makes and the caller decides what
   * that means, picking one value out of a list and clearing the lot included.
   * A prop per field instead costs the interface, the destructure and the
   * handler a line each, so a filter added to the shape is three edits in this
   * file before it is one anywhere else.
   */
  onFilterChange: (patch: Partial<Filters>) => void;
  /**
   * Whether to draw the origin select and the licensed pill: library mode,
   * where harvests and record sets exist.
   */
  offersOrigin: boolean;
  locations: LocationOut[];
  collections: CollectionOut[];
  classifications: ClassificationFacets | undefined;
  showClassificationPanel: boolean;
  onToggleClassificationPanel: () => void;
  /**
   * Which view is drawn, and the way to change it.
   *
   * One value rather than a value, a setter and a flag. `canSet` is false while
   * the library cannot yet say which view a pick would be saved under, so the
   * group is disabled rather than left looking live: the window is the feature
   * flags being in flight, and `app/hooks.ts` says why a write in it cannot be
   * allowed through.
   */
  view: RememberedPerScope<CatalogueMode, LibraryView>;
}

/** A filter arrived at by following a link, shown with a way to take it off. */
function FilterChip({
  label,
  value,
  onClear,
}: {
  label: string;
  value: string;
  onClear: () => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="mt-2">
      <span className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full bg-accent-50 border border-accent-200 text-accent-800 dark:bg-accent-950 dark:border-accent-900 dark:text-accent-300">
        {label}: {value}
        <button
          type="button"
          onClick={onClear}
          aria-label={t("common.clearSelection")}
          className="opacity-60 hover:opacity-100 leading-none"
        >
          ×
        </button>
      </span>
    </div>
  );
}

/**
 * A pill that folds a picker panel open, with the number of picks it holds and
 * a way to clear them. The panel is `children`, drawn only while open.
 */
function PanelToggle({
  icon,
  label,
  count,
  isOpen,
  onToggle,
  onClear,
  children,
}: {
  icon: IconName;
  label: string;
  count: number;
  isOpen: boolean;
  onToggle: () => void;
  onClear: () => void;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <>
      <div className="mt-2">
        <button
          onClick={onToggle}
          className={`text-sm px-3 py-1 rounded-full border transition-colors inline-flex items-center gap-1.5 ${
            count > 0
              ? "bg-accent-fill border-accent-fill text-on-accent"
              : "border-paper-200 text-paper-600 bg-paper-0 hover:border-accent-300 " +
                "dark:bg-paper-900 dark:border-paper-700 dark:text-paper-300"
          }`}
        >
          <Icon name={icon} className="w-3.5 h-3.5" /> {label}{" "}
          {count > 0 && `(${count})`}
          <Icon
            name="chevron"
            className={`w-3 h-3 opacity-70 transition-transform duration-150 ${
              isOpen ? "-rotate-90" : "rotate-90"
            }`}
          />
        </button>
        {count > 0 && (
          <button
            onClick={onClear}
            className="ml-2 text-xs text-paper-600 hover:text-paper-800 underline dark:text-paper-400 dark:hover:text-paper-300"
          >
            {t("library.clear")}
          </button>
        )}
      </div>

      {isOpen && (
        <div className="mt-2 p-3 bg-paper-50 rounded-xl border border-paper-100 dark:bg-paper-900 dark:border-paper-800">
          {children}
        </div>
      )}
    </>
  );
}

/** The two props every control below reads: the filters, and the one way to change them. */
type FilterControlProps = Pick<BookFiltersProps, "filters" | "onFilterChange">;

const SELECT_CLASS =
  "text-xs px-2 py-1 rounded-lg border border-paper-200 bg-paper-0 text-paper-600 dark:border-paper-700 dark:bg-paper-900 dark:text-paper-300";

/** The reading status pills, then the sort select and the view group beside them. */
function StatusStrip({
  filters,
  onFilterChange,
  view,
}: FilterControlProps & Pick<BookFiltersProps, "view">) {
  const { t } = useTranslation();
  return (
    <div className="flex items-center gap-2 mt-3 overflow-x-auto pb-1">
      <div className="flex gap-2 flex-1">
        {STATUS_FILTERS.map((option) => (
          <button
            key={option.label}
            onClick={() => onFilterChange({ status: option.value })}
            aria-pressed={filters.status === option.value}
            className={`shrink-0 text-sm px-3 py-1 rounded-full border transition-colors ${
              filters.status === option.value
                ? "bg-accent-fill border-accent-fill text-on-accent"
                : "border-paper-200 text-paper-600 bg-paper-0 hover:border-accent-300 " +
                  "dark:bg-paper-900 dark:border-paper-700 dark:text-paper-300"
            }`}
          >
            {t(option.label)}
          </button>
        ))}
      </div>
      <select
        value={filters.sort}
        onChange={(event) =>
          onFilterChange({ sort: event.target.value as Filters["sort"] })
        }
        aria-label={t("library.sortLabel")}
        className="shrink-0 text-sm px-2 py-1 rounded-lg border border-paper-200 bg-paper-0 text-paper-600 dark:border-paper-700 dark:bg-paper-900 dark:text-paper-300"
      >
        {SORT_OPTIONS.map((option) => (
          <option key={option.value} value={option.value}>
            {t(option.label)}
          </option>
        ))}
      </select>

      {/* Beside the sort, because both answer "how am I looking at this",
          rather than up with the filters, which answer "at what". */}
      <div
        role="group"
        aria-label={t("library.viewLabel")}
        className="shrink-0 flex rounded-lg border border-paper-200 dark:border-paper-700"
      >
        {VIEW_OPTIONS.map((option) => (
          <button
            key={option.value}
            type="button"
            onClick={() => view.set(option.value)}
            aria-pressed={view.value === option.value}
            // `disabled` rather than a hidden group: the buttons say which
            // view is on, and taking them away for a paint would move the
            // strip under the reader's finger.
            disabled={!view.canSet}
            // **The house `disabled:opacity` is on the unpressed arm only.**
            // `opacity` on a button composites its fill and its text
            // together, and on the pressed arm that pair is
            // `on-accent`/`accent-fill`, which `palettes.test.ts` floors at
            // 4.5:1 and which halves to 2.83:1 light and 3.52:1 dark under
            // it. `ColumnPicker` records those figures where it hit the same
            // wall. Leaving the pressed button undimmed also keeps the group
            // answering which view is on while it cannot be changed.
            className={`px-2.5 py-1 text-sm transition-colors first:rounded-l-md last:rounded-r-md disabled:cursor-not-allowed ${
              view.value === option.value
                ? "bg-accent-fill text-on-accent"
                : "bg-paper-0 text-paper-600 hover:text-accent-700 " +
                  "disabled:opacity-50 " +
                  "dark:bg-paper-900 dark:text-paper-300 dark:hover:text-accent-300"
            }`}
          >
            {t(option.label)}
          </button>
        ))}
      </div>
    </div>
  );
}

/**
 * A second row rather than more pills in the first: ownership and reading
 * status are independent, and mixing them into one strip would suggest
 * picking one clears the other.
 */
function OwnershipStrip({
  filters,
  onFilterChange,
  offersLicensed,
}: FilterControlProps & { offersLicensed: boolean }) {
  const { t } = useTranslation();
  const options = offersLicensed
    ? [...OWNERSHIP_FILTERS, LICENSED_FILTER]
    : OWNERSHIP_FILTERS;
  return (
    <div
      className="flex items-center gap-2 mt-2 overflow-x-auto pb-1"
      role="group"
      aria-label={t("ownership.label")}
    >
      <span className="shrink-0 text-xs text-paper-600 dark:text-paper-400">
        {t("ownership.label")}
      </span>
      {options.map((option) => (
        <button
          key={option.label}
          onClick={() => onFilterChange({ ownership: option.value })}
          aria-pressed={filters.ownership === option.value}
          className={`shrink-0 text-xs px-2.5 py-1 rounded-full border transition-colors ${
            filters.ownership === option.value
              ? "bg-amber-500 border-amber-500 text-white"
              : "border-paper-200 text-paper-600 bg-paper-0 hover:border-amber-300 " +
                "dark:bg-paper-900 dark:border-paper-700 dark:text-paper-300"
          }`}
        >
          {t(option.label)}
        </button>
      ))}
    </div>
  );
}

/** The format, lending and label selects and the discuss toggle: what kind of copy this is. */
function CopyFilters({ filters, onFilterChange }: FilterControlProps) {
  const { t } = useTranslation();
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2">
      <FilterSelect
        value={filters.format}
        options={FORMAT_FILTERS}
        label={t("copy.format")}
        onPick={(chosen) =>
          onFilterChange({ format: chosen as Filters["format"] })
        }
      />

      {/* Beside the format, because both narrow what kind of copy this is
          rather than what the reader has done with it. */}
      <FilterSelect
        value={filters.lending}
        options={LENDING_FILTERS}
        label={t("lending.label")}
        onPick={(chosen) =>
          onFilterChange({ lending: chosen as Filters["lending"] })
        }
      />

      <FilterSelect
        value={filters.noLabel}
        options={NO_LABEL_FILTERS}
        label={t("labels.filterLabel")}
        onPick={(chosen) =>
          onFilterChange({ noLabel: chosen as Filters["noLabel"] })
        }
      />

      {/* A toggle rather than a third dropdown: it has one useful state.
          The books nobody has offered to talk about are the whole library,
          which is what the button already off shows. */}
      <button
        type="button"
        onClick={() => onFilterChange({ discuss: !filters.discuss })}
        aria-pressed={filters.discuss}
        className={`shrink-0 text-xs px-2.5 py-1 rounded-full border transition-colors ${
          filters.discuss
            ? "bg-accent-fill border-accent-fill text-on-accent"
            : "border-paper-200 text-paper-600 bg-paper-0 hover:border-accent-300 " +
              "dark:bg-paper-900 dark:border-paper-700 dark:text-paper-300"
        }`}
      >
        {t("discuss.badge")}
      </button>
    </div>
  );
}

/**
 * One select over a list of labelled options, where the empty option stands
 * for no filter at all and is reported as `null`.
 */
function FilterSelect({
  value,
  options,
  label,
  onPick,
}: {
  value: string | null | undefined;
  options: readonly { label: MessageKey; value: string | null }[];
  label: string;
  onPick: (chosen: string | null) => void;
}) {
  const { t } = useTranslation();
  return (
    <select
      value={value ?? ""}
      onChange={(event) => onPick(event.target.value || null)}
      aria-label={label}
      className={SELECT_CLASS}
    >
      {options.map((option) => (
        <option key={option.label} value={option.value ?? ""}>
          {t(option.label)}
        </option>
      ))}
    </select>
  );
}

/** The collection filter a select option stands for: none, the unfiled books, or one id. */
function collectionFrom(chosen: string): Filters["collection"] {
  if (chosen === "") return null;
  return chosen === "unfiled" ? "unfiled" : Number(chosen);
}

/**
 * Drawn only once a library has divided its shelf: a picker offering one
 * option, "Any collection", is a control that cannot do anything.
 *
 * **Or whenever a collection is being filtered on**, which is not the same
 * condition and is the one that bites. An admin deleting the collection
 * somebody else is browsing empties the list while the id stays in filter
 * state and keeps being sent, so on `length > 0` alone the picker vanishes and
 * leaves an empty grid with no control to clear it. `LocationFilter` has the
 * same second clause.
 *
 * Deliberately **not** clearing a filter whose id is absent from the list,
 * which is the other obvious fix and is wrong: `collections` is `[]` while the
 * query is in flight, so it would wipe a `?collection=4` deep link on first
 * render. The grid's empty state already says "adjust your filters", because
 * `hasActiveFilters` counts this one.
 */
function CollectionFilter({
  filters,
  onFilterChange,
  collections,
}: FilterControlProps & Pick<BookFiltersProps, "collections">) {
  const { t } = useTranslation();
  if (collections.length === 0 && filters.collection === null) return null;
  return (
    <div className="mt-2">
      <select
        value={filters.collection === null ? "" : String(filters.collection)}
        onChange={(event) =>
          onFilterChange({ collection: collectionFrom(event.target.value) })
        }
        aria-label={t("collections.label")}
        className={SELECT_CLASS}
      >
        <option value="">{t("collections.filterAll")}</option>
        {collections.map((collection) => (
          <option key={collection.id} value={collection.id}>
            {collection.name} ({collection.book_count})
          </option>
        ))}
        {/* Last, and separate: "in none of them" is not one of them. It is
            how somebody finds what they have not filed yet, which is the
            job the whole feature creates. */}
        <option value="unfiled">{t("collections.filterUnfiled")}</option>
      </select>
    </div>
  );
}

/**
 * Harvested books or every other, so a member can review what harvesting
 * brought in. Library mode only, where the API answers it.
 */
function OriginFilter({ filters, onFilterChange }: FilterControlProps) {
  const { t } = useTranslation();
  return (
    <div className="mt-2">
      <FilterSelect
        value={filters.origin}
        options={ORIGIN_FILTERS}
        label={t("library.originLabel")}
        onPick={(chosen) =>
          onFilterChange({ origin: chosen as Filters["origin"] })
        }
      />
    </div>
  );
}

/** Drawn while the library has a location, or one is being filtered on. */
function LocationFilter({
  filters,
  onFilterChange,
  locations,
}: FilterControlProps & Pick<BookFiltersProps, "locations">) {
  const { t } = useTranslation();
  if (locations.length === 0 && !filters.location) return null;
  return (
    <div className="mt-2">
      <select
        value={filters.location ?? ""}
        onChange={(event) =>
          onFilterChange({ location: event.target.value || null })
        }
        aria-label={t("location.label")}
        className={SELECT_CLASS}
      >
        <option value="">{t("location.filterAll")}</option>
        {locations.map((place) => (
          <option key={place.name} value={place.name}>
            {place.name} ({place.book_count})
          </option>
        ))}
      </select>
    </div>
  );
}

/**
 * The status pills, the sort select, and the two collapsible panels.
 * Presentational.
 */
export default function BookFilters({
  filters,
  tags,
  showTagPanel,
  onToggleTagPanel,
  onFilterChange,
  offersOrigin,
  locations,
  collections,
  classifications,
  showClassificationPanel,
  onToggleClassificationPanel,
  view,
}: BookFiltersProps) {
  const { t } = useTranslation();

  return (
    <>
      <StatusStrip
        filters={filters}
        onFilterChange={onFilterChange}
        view={view}
      />
      <OwnershipStrip
        filters={filters}
        onFilterChange={onFilterChange}
        offersLicensed={offersOrigin}
      />
      <CopyFilters filters={filters} onFilterChange={onFilterChange} />
      <CollectionFilter
        filters={filters}
        onFilterChange={onFilterChange}
        collections={collections}
      />
      <LocationFilter
        filters={filters}
        onFilterChange={onFilterChange}
        locations={locations}
      />
      {offersOrigin && (
        <OriginFilter filters={filters} onFilterChange={onFilterChange} />
      )}

      {/* An author filter is arrived at by following a link, like the series
          one below, so it is a removable chip rather than a dropdown over
          every name on the shelf. The chip shows the key, which is what the
          link carried: the display name is on the authors page, and showing it
          here would need a second request to find out what it is. */}
      {filters.author && (
        <FilterChip
          label={t("authors.label")}
          value={filters.author}
          onClear={() => onFilterChange({ author: null })}
        />
      )}

      {/* A harvest run is arrived at by following the link a run's result
          offers, so it is a removable chip; the run's id is all the link
          carried. Null outside library mode, where `useLibrary` holds it. */}
      {filters.harvest !== null && (
        <FilterChip
          label={t("library.harvestRun")}
          value={String(filters.harvest)}
          onClear={() => onFilterChange({ harvest: null })}
        />
      )}

      {/* A series filter is arrived at by following a link from a book, so it
          is shown as a removable chip rather than as another dropdown. */}
      {filters.series && (
        <FilterChip
          label={t("series.label")}
          value={filters.series}
          onClear={() => onFilterChange({ series: null })}
        />
      )}

      <PanelToggle
        icon="tag"
        label={t("library.tags")}
        count={filters.tagIds.length}
        isOpen={showTagPanel}
        onToggle={onToggleTagPanel}
        onClear={() => onFilterChange({ tagIds: [] })}
      >
        <TagPicker
          tags={tags}
          selectedIds={filters.tagIds}
          onToggle={(tagId) =>
            onFilterChange(toggledFilter(filters, "tagIds", tagId))
          }
        />
      </PanelToggle>

      {/* Beside the tag pill and never inside it. The two filter the same
          shelf and mean different things: a tag is this library's word, a
          heading is a published scheme's. Folding them into one control would
          be the flattening the whole store exists to avoid. */}
      <PanelToggle
        icon="library"
        label={t("classification.filter")}
        // Both groups count towards one badge, because the pill is one control
        // and "3" beside it should mean three things are narrowing the shelf.
        count={filters.headings.length + filters.ddcDivisions.length}
        isOpen={showClassificationPanel}
        onToggle={onToggleClassificationPanel}
        // Both facets, because the badge counts both: one control says how
        // many things are narrowing the shelf, so one clear has to take them
        // all off.
        onClear={() => onFilterChange({ headings: [], ddcDivisions: [] })}
      >
        <ClassificationPicker
          facets={classifications}
          selectedHeadings={filters.headings}
          selectedDivisions={filters.ddcDivisions}
          onToggleHeading={(heading) =>
            onFilterChange(toggledFilter(filters, "headings", heading))
          }
          onToggleDivision={(division) =>
            onFilterChange(toggledFilter(filters, "ddcDivisions", division))
          }
        />
      </PanelToggle>
    </>
  );
}
