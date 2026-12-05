import { useState } from "react";

import {
  BookCondition,
  type StatisticsIdleOut,
  type StatisticsWeedingOut,
} from "../../../api/generated/model";
import { Button, ErrorState, Spinner } from "../../../components";
import { useTranslation, type MessageKey, type Translate } from "../../../i18n";
import { toCsv, type CsvCell } from "../../../lib/csv";
import { monthLabel, numericDate } from "../../../lib/date";
import { saveCsv, useWeeding } from "../hooks";

/** The horizons offered, in months; the first one shown is the server's default. */
const HORIZONS = [12, 24, 36, 60, 120] as const;
const FIRST_HORIZON = 24;

const CONDITIONS: Record<BookCondition, MessageKey> = {
  [BookCondition.new]: "copy.condition.new",
  [BookCondition.good]: "copy.condition.good",
  [BookCondition.fair]: "copy.condition.fair",
  [BookCondition.poor]: "copy.condition.poor",
  [BookCondition.ex_library]: "copy.condition.ex_library",
  [BookCondition.damaged]: "copy.condition.damaged",
};

/** The columns, in the order the design gives the export: no borrower in any. */
const COLUMNS: readonly MessageKey[] = [
  "libraryStats.weeding.accession",
  "libraryStats.weeding.book",
  "libraryStats.weeding.location",
  "libraryStats.weeding.collection",
  "libraryStats.weeding.added",
  "libraryStats.weeding.lastLent",
  "libraryStats.weeding.loans",
  "libraryStats.weeding.condition",
];

/**
 * One copy's cells. Dates go out as ISO, which every spreadsheet reads as a
 * date whatever its locale; the screen writes them in the reader's.
 */
function cellsOf(copy: StatisticsIdleOut, t: Translate): CsvCell[] {
  return [
    copy.accession,
    copy.title,
    copy.location,
    copy.collection,
    copy.added_at.slice(0, 10),
    copy.last_lent === null ? null : copy.last_lent.slice(0, 7),
    copy.loans,
    copy.condition === null ? null : t(CONDITIONS[copy.condition]),
  ];
}

/**
 * The file's last row where the server sent fewer copies than are idle: a
 * librarian weeding from the file alone would otherwise not know it is short.
 */
function shortfall(list: StatisticsWeedingOut, t: Translate): CsvCell[][] {
  if (list.copies.length >= list.total) return [];
  const shown = { shown: list.copies.length, total: list.total };
  return [[t("libraryStats.weeding.shown", shown)]];
}

/** Hand the list to the browser as a CSV download. */
function download(list: StatisticsWeedingOut, t: Translate, locale: string) {
  const header = COLUMNS.map((column) => t(column));
  const text = toCsv(
    [
      header,
      ...list.copies.map((copy) => cellsOf(copy, t)),
      ...shortfall(list, t),
    ],
    locale,
  );
  saveCsv(text, `${t("libraryStats.weeding.fileName")}-${list.months}.csv`);
}

/**
 * The weeding list (USE4): copies held that came before, and were not lent
 * in, the chosen number of months, the longest idle first, with its CSV.
 * It reads no period, so the period bar leaves it alone.
 */
export default function WeedingList() {
  const { t } = useTranslation();
  const [months, setMonths] = useState<number>(FIRST_HORIZON);
  const { table, isLoading, error } = useWeeding(months);
  return (
    <section className="flex flex-col gap-2 text-sm">
      <h2 className="font-medium">{t("libraryStats.weeding.title")}</h2>
      <label className="flex items-center gap-2">
        {t("libraryStats.weeding.horizon")}
        <select
          className="field w-auto"
          value={months}
          onChange={(event) => setMonths(Number(event.target.value))}
        >
          {HORIZONS.map((horizon) => (
            <option key={horizon} value={horizon}>
              {t("libraryStats.weeding.months", { count: horizon })}
            </option>
          ))}
        </select>
      </label>
      <Body list={table} isLoading={isLoading} error={error} />
    </section>
  );
}

function Body({
  list,
  isLoading,
  error,
}: {
  list: StatisticsWeedingOut | undefined;
  isLoading: boolean;
  error: unknown;
}) {
  const { t } = useTranslation();
  if (isLoading) return <Spinner label={t("libraryStats.loading")} />;
  if (error || !list) {
    return (
      <ErrorState error={error} fallback={t("libraryStats.couldNotLoad")} />
    );
  }
  return <Listed list={list} />;
}

function Listed({ list }: { list: StatisticsWeedingOut }) {
  const { t, locale } = useTranslation();
  if (list.copies.length === 0) {
    return (
      <p className="text-paper-600 dark:text-paper-400">
        {t("libraryStats.weeding.none")}
      </p>
    );
  }
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-paper-600 dark:text-paper-400">
          {t("libraryStats.weeding.shown", {
            shown: list.copies.length,
            total: list.total,
          })}
        </p>
        <Button variant="secondary" onClick={() => download(list, t, locale)}>
          {t("libraryStats.weeding.download")}
        </Button>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left">
          <thead>
            <tr>
              {COLUMNS.map((column) => (
                <th key={column} className="px-2">
                  {t(column)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {list.copies.map((copy) => (
              <tr key={copy.book_id}>
                <td className="px-2">{copy.accession}</td>
                <td className="px-2">{copy.title}</td>
                <td className="px-2">{copy.location}</td>
                <td className="px-2">{copy.collection}</td>
                <td className="px-2">{numericDate(copy.added_at, locale)}</td>
                <td className="px-2">
                  {copy.last_lent === null
                    ? t("libraryStats.weeding.never")
                    : monthLabel(copy.last_lent.slice(0, 7), locale)}
                </td>
                <td className="px-2 tabular-nums">
                  {new Intl.NumberFormat(locale).format(copy.loans)}
                </td>
                <td className="px-2">
                  {copy.condition === null ? "" : t(CONDITIONS[copy.condition])}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
