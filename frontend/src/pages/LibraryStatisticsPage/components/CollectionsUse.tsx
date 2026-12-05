import type { StatisticsCollectionOut } from "../../../api/generated/model";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { useCollectionsUse } from "../hooks";
import type { PeriodChoice } from "../types";

/** A figure in this format, or an empty cell where there is none. */
function formatted(value: number | null, format: Intl.NumberFormat): string {
  return value === null ? "" : format.format(value);
}

/** A ratio, or nothing where its denominator is zero. */
function ratio(over: number, under: number): number | null {
  return under === 0 ? null : over / under;
}

/**
 * Each collection's use, worked out from the counts the server sends:
 * turnover (loans over copies, USE1), relative use (its share of the loans
 * over its share of the copies, USE7) and the share of its copies idle (USE5).
 */
function figuresOf(
  row: StatisticsCollectionOut,
  loans: number,
  copies: number,
) {
  const loanShare = ratio(row.issues, loans);
  const copyShare = ratio(row.copies, copies);
  return {
    turnover: ratio(row.issues, row.copies),
    relativeUse:
      loanShare === null || copyShare === null
        ? null
        : ratio(loanShare, copyShare),
    idleShare: ratio(row.idle, row.copies),
  };
}

/**
 * The collection tab's table: every collection the reader may be told of,
 * with copies, loans in the period and the figures above. A collection the
 * reader may not be told of has no row; the server decides which.
 */
export default function CollectionsUse({ choice }: { choice: PeriodChoice }) {
  const { t } = useTranslation();
  const { table, isAsked, isLoading, error } = useCollectionsUse(choice);
  if (!isAsked) return null;
  if (isLoading) return <Spinner label={t("libraryStats.loading")} />;
  if (error || !table) {
    return (
      <ErrorState error={error} fallback={t("libraryStats.couldNotLoad")} />
    );
  }
  return (
    <section className="flex flex-col gap-1 text-sm">
      <h2 className="font-medium">{t("libraryStats.collections.title")}</h2>
      {!table.complete && (
        <p className="text-xs text-bloom-700 dark:text-bloom-300">
          {t("libraryStats.partial")}
        </p>
      )}
      <Rows rows={table.collections} idleMonths={table.idle_months} />
    </section>
  );
}

function Rows({
  rows,
  idleMonths,
}: {
  rows: StatisticsCollectionOut[];
  idleMonths: number;
}) {
  const { t } = useTranslation();
  // The filed nowhere row is always sent, so an empty library is one row of zeros.
  if (rows.every((row) => row.copies === 0 && row.issues === 0)) {
    return (
      <p className="text-paper-600 dark:text-paper-400">
        {t("libraryStats.collections.none")}
      </p>
    );
  }
  const loans = rows.reduce((sum, row) => sum + row.issues, 0);
  const copies = rows.reduce((sum, row) => sum + row.copies, 0);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left">
        <thead>
          <tr>
            <th className="px-2">{t("libraryStats.collections.collection")}</th>
            <th className="px-2 text-right">
              {t("libraryStats.collections.copies")}
            </th>
            <th className="px-2 text-right">
              {t("libraryStats.collections.issues")}
            </th>
            <th className="px-2 text-right">
              {t("libraryStats.collections.turnover")}
            </th>
            <th className="px-2 text-right">
              {t("libraryStats.collections.relativeUse")}
            </th>
            <th className="px-2 text-right">
              {t("libraryStats.collections.idle", { months: idleMonths })}
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <Row
              key={row.collection_id ?? "unfiled"}
              row={row}
              loans={loans}
              copies={copies}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Row({
  row,
  loans,
  copies,
}: {
  row: StatisticsCollectionOut;
  loans: number;
  copies: number;
}) {
  const { t, locale } = useTranslation();
  const counted = new Intl.NumberFormat(locale);
  const decimal = new Intl.NumberFormat(locale, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  const percent = new Intl.NumberFormat(locale, {
    style: "percent",
    maximumFractionDigits: 0,
  });
  const figures = figuresOf(row, loans, copies);
  return (
    <tr>
      <td className="px-2">
        {row.name ?? t("libraryStats.collections.unfiled")}
      </td>
      <td className="px-2 text-right tabular-nums">
        {counted.format(row.copies)}
      </td>
      <td className="px-2 text-right tabular-nums">
        {counted.format(row.issues)}
      </td>
      <td className="px-2 text-right tabular-nums">
        {formatted(figures.turnover, decimal)}
      </td>
      <td className="px-2 text-right tabular-nums">
        {formatted(figures.relativeUse, decimal)}
      </td>
      <td className="px-2 text-right tabular-nums">
        {formatted(figures.idleShare, percent)}
      </td>
    </tr>
  );
}
