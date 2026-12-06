import { useState } from "react";
import type {
  OpeningSpan,
  StatisticsBusyHourOut,
} from "../../../api/generated/model";
import { Button, ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { shortWeekdayName } from "../../../lib/date";
import { useBusyTimes } from "../hooks";
import type { PeriodChoice } from "../types";

const HOURS = Array.from({ length: 24 }, (_, hour) => hour);
const WEEKDAYS = [1, 2, 3, 4, 5, 6, 7];

/** Minutes since midnight of a `HH:MM` wall clock. */
function minuteOf(clock: string): number {
  return Number(clock.slice(0, 2)) * 60 + Number(clock.slice(3, 5));
}

/**
 * Whether any of a day's spans is open during `hour`, so the hour is drawn
 * inside the opening hours. An hour the library opens or closes inside counts.
 */
export function isOpenAt(spans: OpeningSpan[], hour: number): boolean {
  return spans.some(
    (span) =>
      minuteOf(span.opens) < (hour + 1) * 60 &&
      minuteOf(span.closes) > hour * 60,
  );
}

/**
 * The hours tab's heatmap (HRS3): the desk's loans, returns and renewals by
 * weekday and hour over the whole months of the period, with the usual
 * week's opening hours outlined on it. It is a table, so a screen reader
 * reads each cell; the numbers can be shown for copying.
 */
export default function BusyTimes({ choice }: { choice: PeriodChoice }) {
  const { t } = useTranslation();
  const { table, isAsked, isLoading, error } = useBusyTimes(choice);
  const [numbers, setNumbers] = useState(false);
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
      <h2 className="font-medium">{t("libraryStats.busy.title")}</h2>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("libraryStats.busy.caption")}
      </p>
      {!table.complete && (
        <p className="text-xs text-bloom-700 dark:text-bloom-300">
          {t("libraryStats.busy.partial")}
        </p>
      )}
      {table.cells.length === 0 ? (
        <p className="text-paper-600 dark:text-paper-400">
          {t("libraryStats.busy.none")}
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
          <Heatmap cells={table.cells} week={table.week} numbers={numbers} />
        </>
      )}
    </section>
  );
}

function Heatmap({
  cells,
  week,
  numbers,
}: {
  cells: StatisticsBusyHourOut[];
  week: OpeningSpan[][];
  numbers: boolean;
}) {
  const { t, locale } = useTranslation();
  const value = new Map(
    cells.map((cell) => [`${cell.weekday}:${cell.hour}`, cell.value]),
  );
  const most = Math.max(...cells.map((cell) => cell.value), 1);
  const written = new Intl.NumberFormat(locale);
  return (
    <div className="overflow-x-auto">
      <table className="border-separate border-spacing-0.5 text-xs">
        <caption className="sr-only">{t("libraryStats.busy.title")}</caption>
        <thead>
          <tr>
            <th scope="col" className="sr-only">
              {t("libraryStats.busy.weekday")}
            </th>
            {HOURS.map((hour) => (
              <th key={hour} scope="col" className="font-normal tabular-nums">
                {String(hour).padStart(2, "0")}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {WEEKDAYS.map((weekday) => (
            <tr key={weekday}>
              <th scope="row" className="pr-1 text-left font-normal">
                {shortWeekdayName(weekday - 1, locale)}
              </th>
              {HOURS.map((hour) => {
                const count = value.get(`${weekday}:${hour}`) ?? 0;
                const open = isOpenAt(week[weekday - 1] ?? [], hour);
                return (
                  <td
                    key={hour}
                    data-open={open || undefined}
                    className={`h-6 min-w-6 text-center tabular-nums ${open ? "ring-2 ring-paper-700 dark:ring-paper-300" : ""}`}
                    style={{
                      backgroundColor: `color-mix(in oklab, var(--color-accent-600) ${Math.round((count / most) * 100)}%, transparent)`,
                    }}
                  >
                    <span className={numbers ? undefined : "sr-only"}>
                      {written.format(count)}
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
