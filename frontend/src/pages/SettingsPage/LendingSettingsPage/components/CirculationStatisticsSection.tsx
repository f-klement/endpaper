import type {
  CirculationItemOut,
  CirculationMonthOut,
  CirculationStatisticsOut,
} from "../../../../api/generated/model";
import { errorText } from "../../../../components";
import { useTranslation, type Translate } from "../../../../i18n";
import { monthLabel } from "../../../../lib/date";
import { SettingsSection } from "../../../components";
import type { UseCirculationStatisticsResult } from "../hooks";

/**
 * What deleted loans left behind: every counted year, and one year by month and
 * by copy.
 *
 * **No borrower and no day anywhere on it**, because the server holds neither
 * (`models.CirculationMonth`). A copy that was private when it was counted has
 * no title, and is named by its number alone.
 */
export default function CirculationStatisticsSection({
  statistics,
}: {
  statistics: UseCirculationStatisticsResult;
}) {
  const { t } = useTranslation();
  const found = statistics.statistics;
  return (
    <SettingsSection
      title={t("settings.circulationStatistics.title")}
      icon="chart"
    >
      <p className="text-sm">{t("settings.circulationStatistics.intro")}</p>
      {statistics.error ? (
        <p role="alert" className="text-sm text-red-600">
          {errorText(
            statistics.error,
            t("settings.circulationStatistics.failed"),
            t,
          )}
        </p>
      ) : null}
      {found && <Counted found={found} onYear={statistics.showYear} t={t} />}
    </SettingsSection>
  );
}

function Counted({
  found,
  onYear,
  t,
}: {
  found: CirculationStatisticsOut;
  onYear: (year: number) => void;
  t: Translate;
}) {
  if (found.year === null || found.year === undefined) {
    return (
      <p className="text-sm">{t("settings.circulationStatistics.empty")}</p>
    );
  }
  return (
    <>
      <label className="block">
        <span className="text-sm">
          {t("settings.circulationStatistics.year")}
        </span>
        <select
          className="mt-1 block rounded border px-2 py-1"
          value={found.year}
          onChange={(event) => onYear(Number(event.target.value))}
        >
          {found.years.map((counted) => (
            <option key={counted.year} value={counted.year}>
              {counted.year} ({counted.issued})
            </option>
          ))}
        </select>
      </label>
      <MonthTable year={found.year} months={found.months} t={t} />
      <ItemTable items={found.items} t={t} />
    </>
  );
}

function CountHeadings({ t }: { t: Translate }) {
  return (
    <>
      <th className="px-2 text-right">
        {t("settings.circulationStatistics.issued")}
      </th>
      <th className="px-2 text-right">
        {t("settings.circulationStatistics.renewed")}
      </th>
      <th className="px-2 text-right">
        {t("settings.circulationStatistics.returnedLate")}
      </th>
    </>
  );
}

function CountCells({
  count,
}: {
  count: CirculationMonthOut | CirculationItemOut;
}) {
  return (
    <>
      <td className="px-2 text-right">{count.issued}</td>
      <td className="px-2 text-right">{count.renewed}</td>
      <td className="px-2 text-right">{count.returned_late}</td>
    </>
  );
}

function MonthTable({
  year,
  months,
  t,
}: {
  year: number;
  months: CirculationMonthOut[];
  t: Translate;
}) {
  const { locale } = useTranslation();
  return (
    <table className="w-full text-left text-sm">
      <caption className="text-left font-medium">
        {t("settings.circulationStatistics.byMonth")}
      </caption>
      <thead>
        <tr>
          <th className="px-2">{t("settings.circulationStatistics.month")}</th>
          <CountHeadings t={t} />
        </tr>
      </thead>
      <tbody>
        {months.map((month) => (
          <tr key={month.month}>
            <td className="px-2">
              {monthLabel(`${year}-${month.month}`, locale)}
            </td>
            <CountCells count={month} />
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ItemTable({
  items,
  t,
}: {
  items: CirculationItemOut[];
  t: Translate;
}) {
  return (
    <table className="w-full text-left text-sm">
      <caption className="text-left font-medium">
        {t("settings.circulationStatistics.byItem")}
      </caption>
      <thead>
        <tr>
          <th className="px-2">{t("settings.circulationStatistics.item")}</th>
          <CountHeadings t={t} />
        </tr>
      </thead>
      <tbody>
        {items.map((item) => (
          <tr key={item.book_id}>
            <td className="px-2">
              {item.title ??
                t("settings.circulationStatistics.untitledItem", {
                  id: item.book_id,
                })}
            </td>
            <CountCells count={item} />
          </tr>
        ))}
      </tbody>
    </table>
  );
}
