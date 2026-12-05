import type { ReactNode } from "react";

import {
  BookFormat,
  PublicBookSort,
  type PublicTagOut,
} from "../../api/generated/model";
import { tagName, useTranslation, type MessageKey } from "../../i18n";
import { FORMAT_LABELS } from "../types";

/** What a reader of a catalogue without an account narrowed it to. */
export interface CatalogueFilterValues {
  /** The tag whole rather than its id, so it stays offered over an empty list. */
  tag: PublicTagOut | null;
  format: BookFormat | null;
  series: string | null;
  sort: PublicBookSort;
}

export const NO_CATALOGUE_FILTERS: CatalogueFilterValues = {
  tag: null,
  format: null,
  series: null,
  sort: PublicBookSort.title_asc,
};

/**
 * The query parameters for these filters, which both listings name alike.
 * `undefined` for an unset one, so it is left out of the address and the key.
 */
export function catalogueParams(values: CatalogueFilterValues): {
  tags?: string;
  format?: BookFormat;
  series?: string;
  sort: PublicBookSort;
} {
  return {
    tags: values.tag === null ? undefined : String(values.tag.id),
    format: values.format ?? undefined,
    series: values.series ?? undefined,
    sort: values.sort,
  };
}

/** Every `PublicBookSort`, by a `Record` so a sort the backend adds is a compile error here. */
const SORT_LABELS: Record<PublicBookSort, MessageKey> = {
  [PublicBookSort.title_asc]: "sort.title_asc",
  [PublicBookSort.title_desc]: "sort.title_desc",
  [PublicBookSort.author]: "sort.author",
  [PublicBookSort.year_desc]: "sort.year_desc",
  [PublicBookSort.year_asc]: "sort.year_asc",
  [PublicBookSort.series]: "sort.series",
};

/** The two fields of a record the tag and series choices are read off. */
interface Faceted {
  tags?: PublicTagOut[];
  series_name?: string | null;
}

interface CatalogueFiltersProps {
  value: CatalogueFilterValues;
  onChange: (next: CatalogueFilterValues) => void;
  /** The records loaded so far, which the tag and series choices are read off. */
  books: readonly Faceted[];
  /** A filter only one catalogue has, drawn after the shared ones. */
  children?: ReactNode;
}

/**
 * The filters both catalogues without a member's shelf offer: the published one
 * and the one at a station in the building.
 *
 * **Only what `PublicBookSort` and the public listing accept**, because both
 * listings refuse the rest for one reason: a filter or a sort over a withheld
 * column reads that column one request at a time.
 *
 * **The tag and series choices come from the records already loaded**, as no
 * route a reader without an account may call lists the tags. So the choices
 * grow as more pages load, and the one chosen stays offered when the list it
 * narrowed no longer shows it.
 */
export default function CatalogueFilters({
  value,
  onChange,
  books,
  children,
}: CatalogueFiltersProps) {
  const { t, locale } = useTranslation();
  const { tags, series } = choicesOf(books, value);

  return (
    <div
      role="group"
      aria-label={t("catalogueFilters.label")}
      className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4"
    >
      <Choice
        label={t("library.tags")}
        value={value.tag === null ? "" : String(value.tag.id)}
        onChange={(chosen) =>
          onChange({
            ...value,
            tag: tags.find((tag) => String(tag.id) === chosen) ?? null,
          })
        }
      >
        <option value="">{t("catalogueFilters.anyTag")}</option>
        {tags.map((tag) => (
          <option key={tag.id} value={tag.id}>
            {tagName(tag, locale)}
          </option>
        ))}
      </Choice>
      <Choice
        label={t("copy.format")}
        value={value.format ?? ""}
        onChange={(chosen) =>
          onChange({ ...value, format: (chosen || null) as BookFormat | null })
        }
      >
        <option value="">{t("catalogueFilters.anyFormat")}</option>
        {Object.values(BookFormat).map((format) => (
          <option key={format} value={format}>
            {t(FORMAT_LABELS[format])}
          </option>
        ))}
      </Choice>
      <Choice
        label={t("public.fact.series")}
        value={value.series ?? ""}
        onChange={(chosen) => onChange({ ...value, series: chosen || null })}
      >
        <option value="">{t("catalogueFilters.anySeries")}</option>
        {series.map((name) => (
          <option key={name} value={name}>
            {name}
          </option>
        ))}
      </Choice>
      <Choice
        label={t("library.sortLabel")}
        value={value.sort}
        onChange={(chosen) =>
          onChange({ ...value, sort: chosen as PublicBookSort })
        }
      >
        {Object.values(PublicBookSort).map((sort) => (
          <option key={sort} value={sort}>
            {t(SORT_LABELS[sort])}
          </option>
        ))}
      </Choice>
      {children}
    </div>
  );
}

function Choice({
  label,
  value,
  onChange,
  children,
}: {
  label: string;
  value: string;
  onChange: (chosen: string) => void;
  children: ReactNode;
}) {
  return (
    <label className="block text-sm">
      <span className="block font-medium text-paper-700 mb-1 dark:text-paper-200">
        {label}
      </span>
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="field"
      >
        {children}
      </select>
    </label>
  );
}

/**
 * The distinct tags and series of the loaded records, each sorted by name, the
 * chosen ones kept among them: a search that empties the list would otherwise
 * take the chosen option away and leave the select naming none while the
 * filter still narrows.
 */
function choicesOf(
  books: readonly Faceted[],
  chosen: CatalogueFilterValues,
): { tags: PublicTagOut[]; series: string[] } {
  const tags = new Map<number, PublicTagOut>(
    chosen.tag === null ? [] : [[chosen.tag.id, chosen.tag]],
  );
  const series = new Set<string>(chosen.series === null ? [] : [chosen.series]);
  for (const book of books) {
    for (const tag of book.tags ?? []) tags.set(tag.id, tag);
    if (book.series_name) series.add(book.series_name);
  }
  return {
    tags: [...tags.values()].toSorted((a, b) => a.name.localeCompare(b.name)),
    series: [...series].toSorted((a, b) => a.localeCompare(b)),
  };
}
