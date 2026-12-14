import { useState } from "react";
import type { StatisticsUptimeOut } from "../../../api/generated/model";
import { Button, ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import { useDeviceUptime } from "../hooks";
import type { PeriodChoice } from "../types";

/**
 * The day of the month `offset` days after `first`, a `YYYY-MM-DD` day.
 * Worked out in UTC, where no day is 23 or 25 hours long.
 */
function dayOfMonth(first: string, offset: number): number {
  const year = Number(first.slice(0, 4));
  const month = Number(first.slice(5, 7));
  const day = Number(first.slice(8, 10));
  return new Date(Date.UTC(year, month - 1, day + offset)).getUTCDate();
}

/**
 * The devices tab's strip chart (DEV2): each joined Lectern's share online on
 * each day of the whole months of the period, one row a Lectern. It is a
 * table, so a screen reader reads each cell; the numbers can be shown for
 * copying. Admin only, as its route is: the page mounts it for an admin alone.
 */
export default function DeviceUptime({ choice }: { choice: PeriodChoice }) {
  const { t, locale } = useTranslation();
  const { table, isAsked, isLoading, error } = useDeviceUptime(choice);
  const [numbers, setNumbers] = useState(false);
  // The page above already asks for the missing day.
  if (!isAsked) return null;
  if (isLoading) return <Spinner label={t("libraryStats.loading")} />;
  if (error || !table) {
    return (
      <ErrorState error={error} fallback={t("libraryStats.couldNotLoad")} />
    );
  }
  // `first` is a plain day with no time and no zone, so its headings are worked
  // out by day arithmetic in UTC (`dayOfMonth`): no zone applies to it, so none can
  // move a heading to another day.
  const firstDay = table.first;
  return (
    <section className="flex flex-col gap-1 text-sm">
      <h2 className="font-medium">{t("libraryStats.uptime.title")}</h2>
      {firstDay !== null && (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("libraryStats.uptime.caption", {
            first: numericDate(firstDay, locale),
          })}
        </p>
      )}
      {!table.complete && (
        <p className="text-xs text-bloom-700 dark:text-bloom-300">
          {t("libraryStats.busy.partial")}
        </p>
      )}
      {firstDay === null || table.devices.length === 0 ? (
        <p className="text-paper-600 dark:text-paper-400">
          {t("libraryStats.uptime.none")}
        </p>
      ) : (
        <>
          <div>
            <Button
              variant="secondary"
              size="sm"
              aria-pressed={numbers}
              onClick={() => setNumbers(!numbers)}
            >
              {t("libraryStats.busy.numbers")}
            </Button>
          </div>
          <Strip table={table} firstDay={firstDay} numbers={numbers} />
        </>
      )}
    </section>
  );
}

function Strip({
  table,
  firstDay,
  numbers,
}: {
  table: StatisticsUptimeOut;
  firstDay: string;
  numbers: boolean;
}) {
  const { t, locale } = useTranslation();
  const percent = new Intl.NumberFormat(locale, { style: "percent" });
  const length = Math.max(...table.devices.map((row) => row.shares.length));
  // A column is its day, and the days never reorder, so its offset is its key.
  const offsets = Array.from({ length }, (_, offset) => offset);
  return (
    <div className="overflow-x-auto">
      <table className="border-separate border-spacing-0.5 text-xs">
        <caption className="sr-only">{t("libraryStats.uptime.title")}</caption>
        <thead>
          <tr>
            <th scope="col" className="sr-only">
              {t("libraryStats.uptime.device")}
            </th>
            {offsets.map((offset) => (
              <th key={offset} scope="col" className="font-normal tabular-nums">
                {dayOfMonth(firstDay, offset)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.devices.map((row) => (
            <tr key={row.station_id}>
              <th
                scope="row"
                className="pr-1 text-left font-normal whitespace-nowrap"
              >
                {row.label}
              </th>
              {offsets.map((offset) => {
                // Every device's shares run over the same days, from the first
                // to today (`analytics.device_uptime`), so none falls short.
                const share = row.shares[offset] ?? 0;
                return (
                  <td
                    key={offset}
                    className="h-6 min-w-6 text-center tabular-nums"
                    style={{
                      backgroundColor: `color-mix(in oklab, var(--color-accent-600) ${share}%, transparent)`,
                    }}
                  >
                    <span className={numbers ? undefined : "sr-only"}>
                      {percent.format(share / 100)}
                    </span>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
