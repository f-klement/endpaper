import { useState } from "react";
import { useLocation, useSearchParams } from "react-router-dom";

import { TagCategory, type PublicTagOut } from "../../api/generated/model";
import { usePublicAvailabilityShown } from "../../app/hooks";
import { Button, EmptyState, ErrorState } from "../../components";
import { useTranslation } from "../../i18n";
import {
  CatalogueFilters,
  LibraryNews,
  NO_CATALOGUE_FILTERS,
  Page,
  PageCount,
  PageHeader,
  SearchBar,
  type CatalogueFilterValues,
} from "../components";
import PublicBookCard from "./components/PublicBookCard";
import PublicShell from "./components/PublicShell";
import {
  useCountTheVisit,
  usePublicCatalogue,
  usePublicNews,
  type UsePublicCatalogueResult,
} from "./hooks";

/**
 * The published catalogue, searched by somebody with no account.
 *
 * **Accessibility is the point of this screen rather than a finish applied to
 * it.** A public catalogue is the surface in this application most likely to be
 * read by a screen reader, on an old browser, on a library's public terminal,
 * and every choice here follows from that:
 *
 * * the results are a real `<ul>` of `<li>`, so a screen reader announces how
 *   many there are and where in them the reader is;
 * * the count sits in an `aria-live="polite"` region, because a search that
 *   changes the list silently changes nothing a non sighted reader can tell;
 * * more results arrive behind a **button**, never by scrolling, so nothing
 *   appends itself under a reader who is still reading, and the button stays
 *   mounted **and focusable** while the next page is on its way rather than
 *   vanishing or going dead under the hand that pressed it. It took two rounds
 *   to keep that promise: the first version unmounted it, and the second
 *   disabled it, which drops focus just as surely;
 * * every card is one link with one accessible name.
 *
 * **A closed catalogue is not an error.** The server answers 404 when nothing
 * is published, which is deliberate (a 403 would confirm that this deployment
 * holds a catalogue it is withholding), so this screen says there is nothing
 * here rather than that something went wrong.
 */
export default function PublicCataloguePage() {
  const { t } = useTranslation();
  const { arrivedQuery, filters, choose } = useAddressedFilters();
  const [query, setQuery] = useState(arrivedQuery);
  const availabilityShown = usePublicAvailabilityShown();
  const [copyIn, setCopyIn] = useState(false);
  // Asked only while offered: the listing refuses it with the gate's 404 otherwise.
  const inNow = availabilityShown && copyIn;
  const catalogue = usePublicCatalogue(query, filters, inNow);
  const news = usePublicNews();
  useCountTheVisit();

  if (closedRatherThanRefused(catalogue.isClosed, inNow, setCopyIn)) {
    return (
      <PublicShell>
        <Page width="narrow">
          <EmptyState
            icon="library"
            title={t("public.closedTitle")}
            hint={t("public.closedHint")}
          />
        </Page>
      </PublicShell>
    );
  }

  return (
    <PublicShell>
      <Page width="wide">
        <PageHeader
          icon="library"
          title={t("public.title")}
          badge={
            catalogue.total > 0 ? (
              <PageCount>{catalogue.total}</PageCount>
            ) : undefined
          }
        />

        <LibraryNews items={news} />

        <div className="mb-5">
          <SearchBar
            onSearch={setQuery}
            initial={query}
            placeholder={t("public.search")}
            label={t("public.searchLabel")}
          />
        </div>

        <CatalogueFilters
          value={filters}
          onChange={choose}
          books={catalogue.books}
        >
          {availabilityShown && (
            <label className="flex items-center gap-2 self-end text-sm text-paper-700 dark:text-paper-200">
              <input
                type="checkbox"
                checked={copyIn}
                onChange={(event) => setCopyIn(event.target.checked)}
              />
              {t("public.onTheShelfNow")}
            </label>
          )}
        </CatalogueFilters>

        <ResultCount catalogue={catalogue} />

        <Results
          catalogue={catalogue}
          narrowed={query !== "" || inNow || anyFilterIn(filters)}
        />
      </Page>
    </PublicShell>
  );
}

/**
 * Announced rather than only drawn. A search that silently swaps the list
 * underneath tells a screen reader nothing at all, and the count is the one
 * fact that says the search did something.
 */
function ResultCount({ catalogue }: { catalogue: UsePublicCatalogueResult }) {
  const { t } = useTranslation();
  return (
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
  );
}

/** The error, the empty answer, or the list with its load more control. */
function Results({
  catalogue,
  narrowed,
}: {
  catalogue: UsePublicCatalogueResult;
  /** Whether a search or a filter is in force, so an empty list is not an empty catalogue. */
  narrowed: boolean;
}) {
  const { t } = useTranslation();
  if (catalogue.error && !catalogue.isClosed) {
    return <ErrorState error={catalogue.error} />;
  }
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
      {/* `role="list"` beside `list-none`, which is not belt and braces:
          Safari and VoiceOver drop list semantics from a `ul` whose
          `list-style` is none, so without it a screen reader stops
          announcing how many records there are and where in them the
          reader is. That is the whole reason the results are a list. */}
      <ul
        role="list"
        className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 list-none p-0"
      >
        {catalogue.books.map((book) => (
          <PublicBookCard key={book.id} book={book} />
        ))}
      </ul>

      {/* A button, not a scroll listener. See the note on the page: this is
          the difference between a reader choosing to load more and content
          arriving under them while they read. */}
      {catalogue.hasMore && <LoadMore catalogue={catalogue} />}
    </>
  );
}

/**
 * **`aria-disabled`, never `disabled`, and that is the whole point of this
 * control.** `Button` puts a real `disabled` attribute on a real `<button>`,
 * and a disabled element is not focusable, so the browser blurs to `<body>`
 * the instant the next page starts loading. That is the same focus drop the
 * unmounting version caused, arrived at by a different mechanism: the reader
 * who pressed this loses their place either way. `aria-disabled` says "not
 * actionable" while leaving it focusable, and the handler declines the second
 * press rather than the DOM declining it.
 */
function LoadMore({ catalogue }: { catalogue: UsePublicCatalogueResult }) {
  const { t } = useTranslation();
  return (
    <div className="mt-6 flex justify-center">
      <Button
        variant="secondary"
        aria-disabled={catalogue.isLoadingMore || undefined}
        aria-busy={catalogue.isLoadingMore || undefined}
        onClick={() => {
          if (catalogue.isLoadingMore) return;
          catalogue.loadMore();
        }}
      >
        {catalogue.isLoadingMore ? t("common.loading") : t("public.loadMore")}
      </Button>
    </div>
  );
}

/** What a heading link carries beside its address: the tag whole, so its name shows at once. */
interface LinkState {
  tag?: PublicTagOut;
}

/** A heading a record links to: an author, a series or a tag. */
type Heading = { author: string } | { series: string } | { tag: PublicTagOut };

/**
 * Where a record's heading links: the catalogue narrowed to it, as a path and
 * the state the link carries. An author is searched for, since the public
 * listing has no author filter; a series and a tag are the filters a reader
 * would pick. `useAddressedFilters` reads the address back.
 */
export function catalogueLink(heading: Heading): {
  to: string;
  state?: LinkState;
} {
  if ("author" in heading) return { to: addressed("q", heading.author) };
  if ("series" in heading) return { to: addressed("series", heading.series) };
  return {
    to: addressed("tags", String(heading.tag.id)),
    state: { tag: heading.tag },
  };
}

function addressed(name: string, value: string): string {
  return `/catalogue?${new URLSearchParams({ [name]: value }).toString()}`;
}

/**
 * Whether the listing's 404 means the catalogue is closed. The flags are
 * cached, so the availability switch may have gone off since they were read,
 * and the listing then refuses a ticked box with the gate's 404. That 404 says
 * nothing about the catalogue, and the closed state would leave the box out of
 * reach under it, so the box is dropped instead and the listing asked again.
 */
function closedRatherThanRefused(
  isClosed: boolean,
  inNow: boolean,
  dropTheBox: (ticked: false) => void,
): boolean {
  if (isClosed && inNow) dropTheBox(false);
  return isClosed && !inNow;
}

/**
 * The filters, of which the series and the tag live in the address: read on
 * every render and written back as they change, so the bar and the listing
 * never disagree, whether the page was reached by a record's linked heading
 * (`catalogueLink`), by the shell's own bare link, or by a reload. The search
 * is read on arrival only: the one an OpenURL link in hands over when it names
 * several titles (`routers/public.py`, `resolve_openurl`), or an author's.
 */
function useAddressedFilters(): {
  arrivedQuery: string;
  filters: CatalogueFilterValues;
  choose: (next: CatalogueFilterValues) => void;
} {
  const [searchParams, setSearchParams] = useSearchParams();
  const carried = (useLocation().state as LinkState | null)?.tag;
  const [chosen, setChosen] = useState(NO_CATALOGUE_FILTERS);
  return {
    arrivedQuery: searchParams.get("q") ?? "",
    filters: filtersFrom(chosen, searchParams, carried),
    choose: (next) => {
      setChosen(next);
      // Replaced rather than pushed, so Back leaves the catalogue rather than
      // stepping through every filter; the tag rides along to keep its name.
      setSearchParams(addressOf(searchParams, next), {
        replace: true,
        state: next.tag === null ? null : { tag: next.tag },
      });
    },
  };
}

/**
 * Whether any filter differs from none, compared value by value: the filters
 * are rebuilt from the address and from each choice, so a set cleared back to
 * nothing is a fresh object, and an identity check would call an empty
 * catalogue a search that found nothing.
 */
function anyFilterIn(filters: CatalogueFilterValues): boolean {
  return (Object.keys(filters) as (keyof CatalogueFilterValues)[]).some(
    (key) => filters[key] !== NO_CATALOGUE_FILTERS[key],
  );
}

/**
 * The filters chosen, with the series and tag the address names. `chosen`
 * itself where the address agrees with it, so a render with nothing new builds
 * nothing new. A tag arrives as its id; its name is the one the
 * link carried, else blank until the first page, every row of which carries the
 * tag, names it.
 */
function filtersFrom(
  chosen: CatalogueFilterValues,
  params: URLSearchParams,
  carried: PublicTagOut | undefined,
): CatalogueFilterValues {
  const series = params.get("series");
  const tagId = Number(params.get("tags") ?? Number.NaN);
  const tag =
    Number.isInteger(tagId) && tagId > 0 ? tagNamed(tagId, carried) : null;
  if (series === chosen.series && tag?.id === chosen.tag?.id) return chosen;
  return { ...chosen, series, tag };
}

function tagNamed(id: number, carried: PublicTagOut | undefined): PublicTagOut {
  return carried?.id === id
    ? carried
    : { id, name: "", category: TagCategory.custom };
}

/** The address with the series and tag of `next` in place of its own, the rest kept. */
function addressOf(
  params: URLSearchParams,
  next: CatalogueFilterValues,
): URLSearchParams {
  const address = new URLSearchParams(params);
  address.delete("series");
  address.delete("tags");
  if (next.series !== null) address.set("series", next.series);
  if (next.tag !== null) address.set("tags", String(next.tag.id));
  return address;
}
