import type { StatisticsSaturationOut } from "../../../api/generated/model";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { useFileSaturation } from "../hooks";
import type { PeriodChoice } from "../types";

/**
 * The digital tab's table (DIG3): each file lending a limited number at once,
 * with the share of the period's days on which every place was taken, the
 * fullest first. A count per title, naming no borrower; which files arrive is
 * the server's decision, over the files this reader may count.
 */
export default function FileSaturation({ choice }: { choice: PeriodChoice }) {
  const { t } = useTranslation();
  const { table, isAsked, isLoading, error } = useFileSaturation(choice);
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
      <h2 className="font-medium">{t("libraryStats.saturation.title")}</h2>
      {!table.complete && table.files.length > 0 && (
        <p className="text-xs text-bloom-700 dark:text-bloom-300">
          {t("libraryStats.partial")}
        </p>
      )}
      <SaturatedFiles table={table} />
    </section>
  );
}

function SaturatedFiles({ table }: { table: StatisticsSaturationOut }) {
  const { t, locale } = useTranslation();
  if (table.files.length === 0) {
    // Incomplete and empty is a member's period holding no whole month, or
    // loans no longer kept: "no file" would then claim what was not counted.
    return (
      <p className="text-paper-600 dark:text-paper-400">
        {t(
          table.complete
            ? "libraryStats.saturation.none"
            : "libraryStats.nothingWhole",
        )}
      </p>
    );
  }
  const written = new Intl.NumberFormat(locale);
  const percent = new Intl.NumberFormat(locale, { style: "percent" });
  // Out of the JSX: `days` is a count here, but other schemas spell a list of
  // dates by that name, and the date rule in `houseRules` reads names.
  const days = table.days;
  const share = (fullDays: number) =>
    percent.format(days ? fullDays / days : 0);
  return (
    <>
      {table.total > table.files.length && (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("libraryStats.saturation.firstOf", {
            shown: written.format(table.files.length),
            total: written.format(table.total),
          })}
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-left">
          <thead>
            <tr>
              <th className="px-2">{t("libraryStats.saturation.book")}</th>
              <th className="px-2 text-right">
                {t("libraryStats.saturation.copies")}
              </th>
              <th className="px-2 text-right">
                {t("libraryStats.saturation.fullDays")}
              </th>
              <th className="px-2 text-right">
                {t("libraryStats.saturation.share")}
              </th>
            </tr>
          </thead>
          <tbody>
            {table.files.map((file) => (
              <tr key={file.book_id}>
                <td className="px-2">{file.title}</td>
                <td className="px-2 text-right tabular-nums">
                  {written.format(file.copies)}
                </td>
                <td className="px-2 text-right tabular-nums">
                  {written.format(file.full_days)}
                </td>
                <td className="px-2 text-right tabular-nums">
                  {share(file.full_days)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
