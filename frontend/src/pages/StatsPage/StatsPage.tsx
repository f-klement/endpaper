import { TagCategory, type StatsOut } from "../../api/generated/model";
import { ErrorState, Spinner } from "../../components";
import { tagName, useTranslation, type MessageKey } from "../../i18n";
import { monthLabel } from "../../lib/date";
import { formatTotal } from "../../lib/money";
import { TAG_CATEGORY_ORDER } from "../types";
import StatSection from "./components/StatSection";
import { useStats } from "./hooks";
import { Page, PageHeader } from "../components";

/**
 * Section headings per category.
 *
 * Whole phrases rather than "By " plus the category name: German does not
 * build the heading the same way, and composing translated fragments is how
 * one language ends up reading like the other.
 */
const CATEGORY_HEADINGS: Record<TagCategory, MessageKey> = {
  [TagCategory.type]: "stats.byType",
  [TagCategory.genre]: "stats.byGenre",
  [TagCategory.age]: "stats.byAge",
  [TagCategory.custom]: "stats.byCustomTag",
};

/**
 * One total per currency and never converted, by the owner's ruling:
 * a rate would need an outside source and a date, and either one
 * chosen silently would make the figure wrong. Priced copies with no
 * currency are counted beside it rather than added to any total.
 */
function PurchaseTotals({ stats }: { stats: StatsOut }) {
  const { t, locale } = useTranslation();
  const purchaseTotals = stats.purchase_totals ?? [];
  const pricedWithoutCurrency = stats.priced_without_currency ?? 0;
  if (purchaseTotals.length === 0 && pricedWithoutCurrency === 0) return null;
  const pricedCopies = purchaseTotals.reduce(
    (total, row) => total + row.copies,
    0,
  );
  return (
    <div className="mt-4 card p-4 text-center">
      {purchaseTotals.length > 0 && (
        <>
          <p className="text-2xl font-bold text-paper-900 tabular-nums dark:text-paper-50">
            {purchaseTotals
              .map((row) => formatTotal(row.total_minor, row.currency, locale))
              .join(" · ")}
          </p>
          <p className="text-xs text-paper-600 mt-0.5 dark:text-paper-400">
            {t("stats.purchaseTotal", {
              count: pricedCopies,
              total: stats.total,
            })}
          </p>
        </>
      )}
      {pricedWithoutCurrency > 0 && (
        <p className="text-xs text-paper-600 mt-0.5 dark:text-paper-400">
          {t("stats.pricedWithoutCurrency", {
            count: pricedWithoutCurrency,
          })}
        </p>
      )}
    </div>
  );
}

/**
 * Two series the server has always sent and this page ignored, so the only
 * question it answered was "what have we bought". Reading is the half people
 * actually come here for.
 */
function ReadingSummary({ stats }: { stats: StatsOut }) {
  const { t } = useTranslation();
  if (stats.average_rating == null) return null;
  const finishedTotal = (stats.finished_by_month ?? []).reduce(
    (total, row) => total + row.count,
    0,
  );
  return (
    <div className="mt-4 grid grid-cols-2 gap-3">
      <div className="card p-4 text-center">
        <p className="text-2xl font-bold text-paper-900 dark:text-paper-50">
          {stats.average_rating.toFixed(1)}
        </p>
        <p className="text-xs text-paper-600 mt-0.5 dark:text-paper-400">
          {t("stats.averageRating", { count: stats.rated_count ?? 0 })}
        </p>
      </div>
      <div className="card p-4 text-center">
        <p className="text-2xl font-bold text-paper-900 dark:text-paper-50">
          {finishedTotal}
        </p>
        <p className="text-xs text-paper-600 mt-0.5 dark:text-paper-400">
          {t("stats.finishedTotal")}
        </p>
      </div>
    </div>
  );
}

export default function StatsPage() {
  const { t, locale } = useTranslation();
  const { stats, isLoading, error, refetch } = useStats();

  if (isLoading) return <Spinner label={t("stats.loading")} />;

  if (error || !stats) {
    return (
      <Page width="narrow">
        <ErrorState
          error={error}
          fallback={t("stats.couldNotLoad")}
          onRetry={refetch}
        />
      </Page>
    );
  }

  return (
    <Page width="narrow">
      <PageHeader icon="chart" title={t("stats.title")} />

      <div className="bg-accent-50 border border-accent-100 rounded-2xl p-5 text-center dark:bg-accent-950">
        <p className="text-5xl font-bold text-accent-700 dark:text-accent-400">
          {stats.total}
        </p>
        <p className="text-sm text-accent-700 mt-1 dark:text-accent-300">
          {t("stats.booksInLibrary")}
        </p>
      </div>

      <PurchaseTotals stats={stats} />

      <ReadingSummary stats={stats} />

      <StatSection
        title={t("stats.finishedByMonth")}
        rows={(stats.finished_by_month ?? []).map((row) => ({
          id: row.month,
          label: monthLabel(row.month, locale),
          count: row.count,
        }))}
        // Books finished is the one chart worth being pleased about, so it is
        // the one that keeps the bloom. Every other bar is the accent.
        colorClass="text-bloom-300"
        labelWidthClass="w-20"
      />

      {/* Pages, not books, and page tracked books only: an audiobook records a
          percent, and converting that into a page count would produce a number
          that adds up with these while meaning something else. The scope is in
          `stats.pagesByMonth` itself, in the parenthesis, because a reader who
          keeps audiobooks has no other way to find out why this total is lower
          than they expect. */}
      <StatSection
        title={t("stats.pagesByMonth")}
        rows={(stats.pages_by_month ?? []).map((row) => ({
          id: row.month,
          label: monthLabel(row.month, locale),
          count: row.count,
        }))}
        colorClass="text-accent-400"
        labelWidthClass="w-20"
        // Pages, not books: four digits is an ordinary month here, and the
        // default column fits three.
        countWidthClass="w-12 tabular-nums"
      />

      <StatSection
        title={t("stats.byMember")}
        rows={stats.per_user.map((row) => ({
          id: row.username,
          label: row.username,
          count: row.count,
        }))}
        colorClass="text-accent-400"
        labelWidthClass="w-24"
      />

      {/* Named collections only, so this section disappears for a library
          that has not divided its shelf. The unfiled books are the difference
          between these and the total above, and the library's own filter is
          where somebody goes to see them. */}
      <StatSection
        title={t("stats.byCollection")}
        rows={(stats.by_collection ?? []).map((row) => ({
          id: row.name,
          label: row.name,
          count: row.count,
        }))}
        colorClass="text-accent-400"
      />

      {TAG_CATEGORY_ORDER.map((category) => (
        <StatSection
          key={category}
          title={t(CATEGORY_HEADINGS[category])}
          rows={stats.by_tag
            .filter((row) => row.category === category)
            // Through `tagName` like every other tag on screen: these rows
            // carry the key for exactly that.
            .map((row) => ({
              id: row.name,
              label: tagName(row, locale),
              count: row.count,
            }))}
          colorClass="text-accent-400"
        />
      ))}

      <StatSection
        title={t("stats.overTime")}
        rows={stats.by_month.map((row) => ({
          id: row.month,
          label: monthLabel(row.month, locale),
          count: row.count,
        }))}
        colorClass="text-accent-400"
        labelWidthClass="w-20"
      />
    </Page>
  );
}
