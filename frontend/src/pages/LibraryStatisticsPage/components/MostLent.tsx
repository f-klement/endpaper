import type { StatisticsLentOut } from "../../../api/generated/model";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { useMostLent } from "../hooks";
import type { PeriodChoice } from "../types";

/**
 * The circulation tab's table: the copies lent most in the period (USE6),
 * most first. Item free and naming no borrower; which copies arrive is the
 * server's decision, over the copies this reader may count.
 */
export default function MostLent({ choice }: { choice: PeriodChoice }) {
  const { t } = useTranslation();
  const { table, isAsked, isLoading, error } = useMostLent(choice);
  // The page above already asks for the missing day.
  if (!isAsked) return null;
  if (isLoading) return <Spinner label={t("libraryStats.loading")} />;
  if (error || !table) {
    return (
      <ErrorState error={error} fallback={t("libraryStats.couldNotLoad")} />
    );
  }
  return (
    <section className="flex flex-col gap-1 text-sm">
      <h2 className="font-medium">{t("libraryStats.mostLent.title")}</h2>
      {!table.complete && (
        <p className="text-xs text-bloom-700 dark:text-bloom-300">
          {t("libraryStats.partial")}
        </p>
      )}
      <Copies copies={table.copies} />
    </section>
  );
}

function Copies({ copies }: { copies: StatisticsLentOut[] }) {
  const { t, locale } = useTranslation();
  if (copies.length === 0) {
    return (
      <p className="text-paper-600 dark:text-paper-400">
        {t("libraryStats.mostLent.none")}
      </p>
    );
  }
  const written = new Intl.NumberFormat(locale);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left">
        <thead>
          <tr>
            <th className="px-2">{t("libraryStats.mostLent.book")}</th>
            <th className="px-2 text-right">
              {t("libraryStats.mostLent.loans")}
            </th>
          </tr>
        </thead>
        <tbody>
          {copies.map((copy) => (
            <tr key={copy.book_id}>
              <td className="px-2">{copy.title}</td>
              <td className="px-2 text-right tabular-nums">
                {written.format(copy.loans)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
