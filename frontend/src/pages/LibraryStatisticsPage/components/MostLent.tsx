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
      {!table.complete && table.copies.length > 0 && (
        <p className="text-xs text-bloom-700 dark:text-bloom-300">
          {t("libraryStats.partial")}
        </p>
      )}
      <Copies copies={table.copies} complete={table.complete} />
    </section>
  );
}

function Copies({
  copies,
  complete,
}: {
  copies: StatisticsLentOut[];
  complete: boolean;
}) {
  const { t, locale } = useTranslation();
  if (copies.length === 0) {
    // Incomplete and empty is a member's period holding no whole month, or
    // loans no longer kept: "nothing was lent" would claim what was not counted.
    return (
      <p className="text-paper-600 dark:text-paper-400">
        {t(
          complete ? "libraryStats.mostLent.none" : "libraryStats.nothingWhole",
        )}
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
