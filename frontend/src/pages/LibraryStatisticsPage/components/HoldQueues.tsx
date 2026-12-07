import type { StatisticsQueuesOut } from "../../../api/generated/model";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { useQueues } from "../hooks";

/**
 * The requests tab's table: the titles somebody waits for now, the longest
 * queue first (REQ7), with the copies a hold could bind and whether the queue
 * reaches the buy ratio per copy (ACQ8). A count per title, naming no patron.
 */
export default function HoldQueues() {
  const { t } = useTranslation();
  const { table, isLoading, error } = useQueues();
  if (isLoading) return <Spinner label={t("libraryStats.loading")} />;
  if (error || !table) {
    return (
      <ErrorState error={error} fallback={t("libraryStats.couldNotLoad")} />
    );
  }
  return (
    <section className="flex flex-col gap-1 text-sm">
      <h2 className="font-medium">{t("libraryStats.queues.title")}</h2>
      <Titles table={table} />
    </section>
  );
}

function Titles({ table }: { table: StatisticsQueuesOut }) {
  const { t, locale } = useTranslation();
  if (table.titles.length === 0) {
    return (
      <p className="text-paper-600 dark:text-paper-400">
        {t("libraryStats.queues.none")}
      </p>
    );
  }
  const written = new Intl.NumberFormat(locale);
  return (
    <>
      {table.total > table.titles.length && (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("libraryStats.queues.firstOf", {
            shown: written.format(table.titles.length),
            total: written.format(table.total),
          })}
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-left">
          <thead>
            <tr>
              <th className="px-2">{t("libraryStats.queues.book")}</th>
              <th className="px-2 text-right">
                {t("libraryStats.queues.waiting")}
              </th>
              <th className="px-2 text-right">
                {t("libraryStats.queues.copies")}
              </th>
              <th className="px-2">{t("libraryStats.queues.buy")}</th>
            </tr>
          </thead>
          <tbody>
            {table.titles.map((row) => (
              <tr key={row.instance_id}>
                <td className="px-2">{row.title}</td>
                <td className="px-2 text-right tabular-nums">
                  {written.format(row.waiting)}
                </td>
                <td className="px-2 text-right tabular-nums">
                  {written.format(row.copies)}
                </td>
                <td className="px-2">
                  {row.buy_signal &&
                    t("libraryStats.queues.buyYes", {
                      ratio: written.format(table.buy_ratio),
                    })}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
