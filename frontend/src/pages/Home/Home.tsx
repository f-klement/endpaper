import { useState } from "react";
import { Link } from "react-router-dom";

import { OwnershipStatus } from "../../api/generated/model";
import { Button, EmptyState, ErrorState } from "../../components";
import { Page, PageCount, PageHeader, SearchBar } from "../components";
import LabelDialog from "../components/LabelDialog";
import { useTranslation } from "../../i18n";
import { fileableCollections } from "../../lib/fileableCollections";
import BookFilters from "./components/BookFilters";
import BookGrid from "./components/BookGrid";
import BookList from "./components/BookList";
import BookTable from "./components/BookTable";
import ChannelAlertBanner from "./components/ChannelAlertBanner";
import ColumnPicker from "./components/ColumnPicker";
import OverdueBanner from "./components/OverdueBanner";
import SavedSearches from "./components/SavedSearches";
import SelectionBar from "./components/SelectionBar";
import UnconfirmedBanner from "./components/UnconfirmedBanner";
import VocabularyOfferBanner from "./components/VocabularyOfferBanner";
import {
  useBookSelection,
  useBrokenSenders,
  useColumnChoice,
  useLibrary,
  useSavedSearches,
  useViewChoice,
  useMyOverdue,
  useUnconfirmedCount,
  useVocabularyOffer,
} from "./hooks";
import { hasActiveFilters, isWishlist } from "./types";

/**
 * The library grid.
 *
 * Composition only: every request lives in `useLibrary` and `useBookSelection`,
 * and each child below receives plain values and callbacks. That is what keeps
 * the components reusable and testable without a query client.
 */
export default function Home({
  isAdmin,
}: {
  /** Whether the reader is an admin, who alone files into a marked collection. */
  isAdmin: boolean;
}) {
  const { t } = useTranslation();
  const library = useLibrary();
  // The three choices this browser remembers, each behind one name. They are
  // not members of `useLibrary`, which returns the library and nothing a
  // browser remembered, and they are read here rather than deeper because the
  // view decides which body this page draws.
  const view = useViewChoice();
  const columns = useColumnChoice();
  const saved = useSavedSearches(library.filters);
  const selection = useBookSelection();
  // Whether the dialog is open and for which ids, as one value. The ids are
  // the selection as it opened, and stay equal to it: the dialog changes no
  // selection and the page behind it is inert while it is up.
  const [labelling, setLabelling] = useState<number[] | null>(null);
  const unconfirmed = useUnconfirmedCount();
  const overdue = useMyOverdue();
  const brokenSenders = useBrokenSenders();
  const vocabularyOffer = useVocabularyOffer();
  const [showTagPanel, setShowTagPanel] = useState(false);
  // Its own flag rather than one "which panel is open" value, so opening the
  // classification panel does not close the tag panel: the two narrow the same
  // shelf and are routinely used together.
  const [showClassificationPanel, setShowClassificationPanel] = useState(false);

  const filtered = hasActiveFilters(library.filters);
  const wishlist = isWishlist(library.filters);

  /** Jump to the unconfirmed books and start ticking them off in one step. */
  function reviewUnconfirmed() {
    library.update({ ownership: OwnershipStatus.unknown });
    selection.start();
  }

  return (
    <Page width="wide">
      <PageHeader
        icon="library"
        title={t(wishlist ? "wishlist.title" : "library.title")}
        badge={library.total > 0 && <PageCount>{library.total}</PageCount>}
        actions={
          <>
            {!selection.isSelecting && library.books.length > 0 && (
              <Button variant="ghost" size="sm" onClick={selection.start}>
                {t("library.select")}
              </Button>
            )}
            {/* A link that looks like the primary button, so the two agree.
              Not <Button as={Link}>: a polymorphic prop is a lot of type
              machinery for one call site. */}
            <Link
              to="/scan"
              className="inline-flex items-center justify-center gap-2 h-10 px-4 rounded-lg text-sm font-medium bg-accent-fill text-on-accent shadow-[var(--shadow-soft)] transition-[background-color,box-shadow,transform] duration-150 ease-[var(--ease-out-soft)] active:scale-[0.97] hover:bg-accent-fill-hover hover:shadow-[var(--shadow-lift)]"
            >
              {t("library.scanButton")}
            </Link>
          </>
        }
      />

      {/* Hidden while selecting: the reader is already doing the thing the
          banner would be asking them to do. All four, for the same reason.

          Overdue first: a book somebody else is holding past its date is the
          one of the four with a person waiting at the other end. The broken
          channel is next because it is about the app rather than the shelf,
          then the unconfirmed nudge, whose books are not going anywhere. The
          vocabulary offer is last: nothing is wrong without a copy, and a
          lookup asks the source live meanwhile. Each renders nothing when it
          has nothing to say, so the usual library page still has none of them. */}
      {!selection.isSelecting && (
        <>
          <OverdueBanner count={overdue} />
          <ChannelAlertBanner senders={brokenSenders} />
          <UnconfirmedBanner count={unconfirmed} onReview={reviewUnconfirmed} />
          <VocabularyOfferBanner
            offer={vocabularyOffer.offer}
            onDismiss={vocabularyOffer.dismiss}
            isDismissing={vocabularyOffer.isDismissing}
          />
        </>
      )}

      <SearchBar onSearch={(query) => library.update({ query })} />

      <BookFilters
        filters={library.filters}
        tags={library.tags}
        showTagPanel={showTagPanel}
        onToggleTagPanel={() => setShowTagPanel((open) => !open)}
        classifications={library.classifications}
        showClassificationPanel={showClassificationPanel}
        onToggleClassificationPanel={() =>
          setShowClassificationPanel((open) => !open)
        }
        onFilterChange={library.update}
        offersOrigin={library.offersOrigin}
        locations={library.locations}
        collections={library.collections}
        view={view}
      />

      <SavedSearches
        saved={saved}
        canSave={filtered}
        // A saved search is a complete filter set, so applying one writes
        // every field. There is no separate whole-set door for that reason.
        onApply={library.update}
      />

      <div className="mt-4">
        <LibraryResults
          library={library}
          view={view}
          columns={columns}
          selection={selection}
          wishlist={wishlist}
          filtered={filtered}
        />
      </div>

      {selection.isSelecting && (
        <SelectionBar
          selectedCount={selection.selectedIds.length}
          isApplying={selection.isApplying}
          result={selection.result}
          resultOf={selection.resultOf}
          error={selection.error}
          tags={library.tags}
          collections={fileableCollections(library.collections, isAdmin)}
          // Only the books actually loaded into the grid. "Select all" cannot
          // honestly mean rows the reader has not paged in yet.
          onSelectAll={() =>
            selection.selectAll(library.books.map((book) => book.id))
          }
          onClear={selection.clear}
          onApply={selection.apply}
          onRun={selection.run}
          onPrintLabels={() => setLabelling(selection.selectedIds)}
          onDone={selection.stop}
          listing={{
            listed: selection.listed,
            isListing: selection.isListing,
            error: selection.listError,
            onSelect: selection.selectListed,
          }}
        />
      )}
      <LabelPrinting bookIds={labelling} onClose={() => setLabelling(null)} />
    </Page>
  );
}

/**
 * What the body of the page shows: the error, the empty state, or the books.
 *
 * Its own component so `Home` stays the composition its docstring says it is;
 * every value comes in from the hooks `Home` already called.
 */
function LibraryResults({
  library,
  view,
  columns,
  selection,
  wishlist,
  filtered,
}: {
  library: ReturnType<typeof useLibrary>;
  view: ReturnType<typeof useViewChoice>;
  columns: ReturnType<typeof useColumnChoice>;
  selection: ReturnType<typeof useBookSelection>;
  wishlist: boolean;
  filtered: boolean;
}) {
  const { t } = useTranslation();
  if (library.error)
    return (
      <ErrorState
        error={library.error}
        fallback={t("library.couldNotLoad")}
        onRetry={library.refetch}
      />
    );
  if (!library.isLoading && library.books.length === 0)
    return <LibraryEmpty wishlist={wishlist} filtered={filtered} />;
  return (
    // Dimmed rather than emptied while a newer search runs. Replacing the
    // grid with skeletons on every keystroke is the flicker this avoids.
    <div
      className={
        library.isStale
          ? "opacity-60 transition-opacity duration-150"
          : "transition-opacity duration-150"
      }
      aria-busy={library.isStale}
    >
      <LibraryShelf
        library={library}
        view={view}
        columns={columns}
        selection={selection}
      />
    </div>
  );
}

/**
 * An empty shelf, saying which empty it is: a wishlist, a filter that matches
 * nothing, or a library with no books yet.
 */
function LibraryEmpty({
  wishlist,
  filtered,
}: {
  wishlist: boolean;
  filtered: boolean;
}) {
  const { t } = useTranslation();
  return (
    <EmptyState
      icon="inbox"
      title={t(wishlist ? "wishlist.empty" : "library.noBooks")}
      hint={
        wishlist
          ? t("wishlist.emptyHint")
          : filtered
            ? t("library.adjustFilters")
            : t("library.scanFirstBook")
      }
    />
  );
}

/** The books, drawn in whichever of the three views applies. */
function LibraryShelf({
  library,
  view,
  columns,
  selection,
}: {
  library: ReturnType<typeof useLibrary>;
  view: ReturnType<typeof useViewChoice>;
  columns: ReturnType<typeof useColumnChoice>;
  selection: ReturnType<typeof useBookSelection>;
}) {
  // Selecting forces the grid: the checkbox lives on a card, and neither the
  // metadata table nor a dense list is where somebody ticks twenty books off.
  // Starting a selection therefore shows the covers again, rather than
  // offering a selection that does nothing.
  //
  // Tested first for that reason: it wins over the remembered view whichever
  // one that is, so a third view could not reintroduce a selection with
  // nothing to tick.
  if (selection.isSelecting || view.value === "grid")
    return (
      <BookGrid
        books={library.books}
        isLoading={library.isLoading}
        hasMore={library.hasMore}
        isLoadingMore={library.isLoadingMore}
        onLoadMore={library.loadMore}
        isSelecting={selection.isSelecting}
        isSelected={selection.isSelected}
        onToggleSelect={selection.toggle}
      />
    );
  if (view.value === "table")
    return (
      <>
        {/* Above the table rather than inside it. The table scrolls sideways
            on a narrow screen, and a control that scrolls away from the thing
            it configures is one the reader has to go and find. */}
        <ColumnPicker choice={columns} />
        <BookTable
          books={library.books}
          columns={columns.columns}
          sort={library.filters.sort}
          onSortChange={(sort) => library.update({ sort })}
          isLoading={library.isLoading}
          hasMore={library.hasMore}
          isLoadingMore={library.isLoadingMore}
          onLoadMore={library.loadMore}
        />
      </>
    );
  return (
    <BookList
      books={library.books}
      isLoading={library.isLoading}
      hasMore={library.hasMore}
      isLoadingMore={library.isLoadingMore}
      onLoadMore={library.loadMore}
    />
  );
}

/** The print dialog, while it has copies to print. */
function LabelPrinting({
  bookIds,
  onClose,
}: {
  bookIds: number[] | null;
  onClose: () => void;
}) {
  if (bookIds === null) return null;
  return <LabelDialog bookIds={bookIds} onClose={onClose} />;
}
