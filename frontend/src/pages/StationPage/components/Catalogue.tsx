import { useState, type ReactNode } from "react";

import {
  ClassificationScheme,
  type VisitBookOut,
} from "../../../api/generated/model";
import { Button, EmptyState, ErrorState } from "../../../components";
import { useTranslation } from "../../../i18n";
import { schemeLabel } from "../../../lib/classificationLabels";
import {
  CatalogueFilters,
  NO_CATALOGUE_FILTERS,
  Page,
  PageCount,
  PageHeader,
  SearchBar,
} from "../../components";
import { useVisitCatalogue, type UseVisitCatalogueResult } from "../hooks";

/** The schemes that place a book on a shelf, as the library table's call number column reads them. */
const CALL_NUMBER_SCHEMES: ReadonlySet<string> = new Set([
  ClassificationScheme.ddc,
  ClassificationScheme.lcc,
]);

/**
 * The station's Catalogue mode: the catalogue in the building, searched at the
 * counter, with how many copies of each title are in and where they stand.
 *
 * **The public catalogue's rows, never the station's member's shelf**, which
 * is the server's rule (`routers/visit.py`) and not one this screen could keep:
 * it draws what `/api/visit` sends. More results arrive behind a button, as in
 * the published catalogue, for that page's reasons. `rowAction` draws under
 * each title what the screen offers for it: the Lectern's typed card request.
 */
export default function Catalogue({
  rowAction,
}: {
  rowAction?: (book: VisitBookOut) => ReactNode;
} = {}) {
  const { t } = useTranslation();
  const [query, setQuery] = useState("");
  const [filters, setFilters] = useState(NO_CATALOGUE_FILTERS);
  const [copyIn, setCopyIn] = useState(false);
  const catalogue = useVisitCatalogue({ query, filters, copyIn });

  if (catalogue.isClosed) {
    return (
      <Page width="narrow">
        <EmptyState
          icon="library"
          title={t("visit.closedTitle")}
          hint={t("visit.closedHint")}
        />
      </Page>
    );
  }

  return (
    <Page width="wide">
      <PageHeader
        icon="library"
        title={t("station.catalogue")}
        badge={
          catalogue.total > 0 ? (
            <PageCount>{catalogue.total}</PageCount>
          ) : undefined
        }
      />
      <div className="mb-5">
        <SearchBar
          onSearch={setQuery}
          placeholder={t("visit.search")}
          label={t("visit.searchLabel")}
        />
      </div>
      <CatalogueFilters
        value={filters}
        onChange={setFilters}
        books={catalogue.books}
      >
        <label className="flex items-center gap-2 self-end text-sm text-paper-700 dark:text-paper-200">
          <input
            type="checkbox"
            checked={copyIn}
            onChange={(event) => setCopyIn(event.target.checked)}
          />
          {t("visit.copyIn")}
        </label>
      </CatalogueFilters>
      <p
        aria-live="polite"
        className="text-sm text-paper-600 dark:text-paper-400 mb-4"
      >
        {catalogue.isLoading
          ? t("common.loading")
          : t(
              catalogue.total === 1
                ? "public.resultCountOne"
                : "public.resultCount",
              { count: catalogue.total },
            )}
      </p>
      <Results
        catalogue={catalogue}
        rowAction={rowAction}
        narrowed={query !== "" || copyIn || filters !== NO_CATALOGUE_FILTERS}
      />
    </Page>
  );
}

/** The listing under the count: an error, nothing found, or the titles and a way to more. */
function Results({
  catalogue,
  narrowed,
  rowAction,
}: {
  catalogue: UseVisitCatalogueResult;
  narrowed: boolean;
  rowAction: ((book: VisitBookOut) => ReactNode) | undefined;
}) {
  const { t } = useTranslation();
  if (catalogue.error) return <ErrorState error={catalogue.error} />;
  if (catalogue.books.length === 0 && !catalogue.isLoading) {
    return (
      <EmptyState
        icon="search"
        title={t("public.noResults")}
        hint={narrowed ? t("public.noResultsHint") : t("public.emptyHint")}
      />
    );
  }
  return (
    <>
      {/* `role="list"` for the reason the published catalogue gives: Safari
          drops list semantics from a `ul` with no list style. */}
      <ul role="list" className="grid gap-2 list-none p-0">
        {catalogue.books.map((book) => (
          <Row key={book.id} book={book} action={rowAction?.(book)} />
        ))}
      </ul>
      {catalogue.hasMore && <LoadMore catalogue={catalogue} />}
    </>
  );
}

/** The button under the titles that asks for the next page, once at a time. */
function LoadMore({ catalogue }: { catalogue: UseVisitCatalogueResult }) {
  const { t } = useTranslation();
  const busy = catalogue.isLoadingMore || undefined;
  return (
    <div className="mt-6 flex justify-center">
      {/* `aria-disabled`, never `disabled`, which would drop focus from
          the hand that pressed it: see `LoadMore` in the published
          catalogue. */}
      <Button
        variant="secondary"
        aria-disabled={busy}
        aria-busy={busy}
        onClick={() => {
          if (!catalogue.isLoadingMore) catalogue.loadMore();
        }}
      >
        {catalogue.isLoadingMore ? t("common.loading") : t("public.loadMore")}
      </Button>
    </div>
  );
}

/** One title: what it is, its call number, its copies on the shelves, and the screen's action. */
function Row({ book, action }: { book: VisitBookOut; action: ReactNode }) {
  const { t } = useTranslation();
  const credit = (book.authors ?? []).join(", ");
  const callNumber = (book.classifications ?? [])
    .filter((entry) => CALL_NUMBER_SCHEMES.has(entry.scheme))
    .map((entry) => `${schemeLabel(entry.scheme, t)} ${entry.number}`)
    .join(" · ");
  const places = book.locations ?? [];

  return (
    <li className="rounded-2xl border border-paper-200 bg-paper-0 p-3 dark:border-paper-800 dark:bg-paper-900">
      <p className="font-medium text-paper-900 dark:text-paper-100">
        {book.title}
      </p>
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {[credit && t("book.by", { author: credit }), book.year, callNumber]
          .filter(Boolean)
          .join(" · ")}
      </p>
      <p className="text-sm text-paper-800 dark:text-paper-200">
        {book.copies
          ? t("visit.copiesIn", {
              in: book.copies_in ?? 0,
              copies: book.copies,
            })
          : t("visit.noCopies")}
        {places.length > 0 &&
          ` · ${t("visit.places", { places: places.join(", ") })}`}
      </p>
      {action}
    </li>
  );
}
