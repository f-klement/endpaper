import type {
  StatisticsUncheckedOut,
  StatisticsWalkOut,
} from "../../../api/generated/model";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation, type MessageKey, type Translate } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import { shelfWalked } from "../../../lib/shelfWalked";
import { useStocktakes } from "../hooks";
import type { PeriodChoice } from "../types";

type WalkCount = Exclude<
  keyof StatisticsWalkOut,
  "location" | "collection" | "started_at" | "closed_at"
>;

/** The figures of a walk drawn as columns after its location and dates, in order. */
const COUNTS: readonly (readonly [WalkCount, MessageKey])[] = [
  ["expected", "libraryStats.walks.expected"],
  ["seen", "libraryStats.walks.seen"],
  ["missing", "libraryStats.walks.missing"],
  ["misplaced", "libraryStats.walks.misplaced"],
  ["unknown", "libraryStats.walks.unknown"],
  ["sightings", "libraryStats.walks.sightings"],
  ["by_search", "libraryStats.walks.bySearch"],
];

/**
 * The stocktake tab's own table and list: each stocktake closed in the
 * period (STK1), and the locations no stocktake checked lately (STK6).
 *
 * Counted by the server over the copies this reader may count now, and
 * naming no starter, so the page draws them as they come.
 */
export default function StocktakeWalks({ choice }: { choice: PeriodChoice }) {
  const { t } = useTranslation();
  const { stocktakes, isAsked, isLoading, error } = useStocktakes(choice);
  // The page above already asks for the missing day; without this the
  // disabled query reads as a failure and says it could not load.
  if (!isAsked) return null;
  if (isLoading) return <Spinner label={t("libraryStats.loading")} />;
  if (error || !stocktakes) {
    return (
      <ErrorState error={error} fallback={t("libraryStats.couldNotLoad")} />
    );
  }
  return (
    <>
      <Walks walks={stocktakes.walks} t={t} />
      <Unchecked unchecked={stocktakes.unchecked} t={t} />
    </>
  );
}

function Walks({ walks, t }: { walks: StatisticsWalkOut[]; t: Translate }) {
  const { locale } = useTranslation();
  if (walks.length === 0) {
    return (
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("libraryStats.walks.none")}
      </p>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <caption className="text-left font-medium">
          {t("libraryStats.walks.title")}
        </caption>
        <thead>
          <tr>
            <th className="px-2">{t("libraryStats.walks.location")}</th>
            <th className="px-2">{t("libraryStats.walks.started")}</th>
            <th className="px-2">{t("libraryStats.walks.closed")}</th>
            {COUNTS.map(([field, name]) => (
              <th key={field} className="px-2 text-right">
                {t(name)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {walks.map((walk, index) => {
            const shelf = shelfWalked(walk.location, walk.collection, t);
            // By place in the list: two walks of one shelf can start and close
            // in the same second, and the list is redrawn whole, never reordered.
            return (
              <tr key={index}>
                <td className="px-2">{shelf}</td>
                <td className="px-2">{numericDate(walk.started_at, locale)}</td>
                <td className="px-2">{numericDate(walk.closed_at, locale)}</td>
                {COUNTS.map(([field]) => (
                  <td key={field} className="px-2 text-right tabular-nums">
                    <Count value={walk[field]} />
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** A walk's count, or a word where a report closed earlier never kept it. */
function Count({ value }: { value: number | null }) {
  const { t, locale } = useTranslation();
  if (value === null) return <>{t("libraryStats.walks.notKept")}</>;
  return <>{new Intl.NumberFormat(locale).format(value)}</>;
}

function Unchecked({
  unchecked,
  t,
}: {
  unchecked: StatisticsUncheckedOut[];
  t: Translate;
}) {
  const { locale } = useTranslation();
  return (
    <section className="flex flex-col gap-1 text-sm">
      <h2 className="font-medium">
        {t("libraryStats.metric.notCheckedLately")}
      </h2>
      {unchecked.length === 0 ? (
        <p className="text-paper-600 dark:text-paper-400">
          {t("libraryStats.unchecked.none")}
        </p>
      ) : (
        <ul className="flex flex-col gap-1">
          {unchecked.map((entry) => (
            <li key={entry.location}>
              {entry.location}:{" "}
              {entry.last_closed === null
                ? t("libraryStats.unchecked.never")
                : t("libraryStats.unchecked.last", {
                    date: numericDate(entry.last_closed, locale),
                  })}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
