import type { StatisticsSystemOut } from "../../../api/generated/model";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { shortMonthDate } from "../../../lib/date";
import { useSystemFacts } from "../hooks";
import { bytes } from "./OverviewTile";

/**
 * The system tab's facts beside its tiles (SYS2, SYS7): the release this page
 * was built from, the schema head the database is stamped at, and the last
 * archive and restore. The release is the page's own, since the backend ships
 * in the same image and knows none. Nothing here names a path or a host.
 */
export default function SystemFacts() {
  const { t } = useTranslation();
  const { table, isLoading, error } = useSystemFacts();
  if (isLoading) return <Spinner label={t("libraryStats.loading")} />;
  if (error || !table) {
    return (
      <ErrorState error={error} fallback={t("libraryStats.couldNotLoad")} />
    );
  }
  return <Facts facts={table} />;
}

function Facts({ facts }: { facts: StatisticsSystemOut }) {
  const { t, locale } = useTranslation();
  const never = t("libraryStats.system.never");
  const rows: [MessageKey, string][] = [
    ["libraryStats.system.release", __APP_VERSION__],
    ["libraryStats.system.schema", facts.schema_head ?? never],
    [
      "libraryStats.system.archived",
      facts.archived_at ? shortMonthDate(facts.archived_at, locale) : never,
    ],
    [
      "libraryStats.system.archiveSize",
      facts.archive_bytes === null ? never : bytes(facts.archive_bytes, locale),
    ],
    [
      "libraryStats.system.restored",
      facts.restored_at ? shortMonthDate(facts.restored_at, locale) : never,
    ],
  ];
  return (
    <section className="flex flex-col gap-1 text-sm">
      <h2 className="font-medium">{t("libraryStats.system.title")}</h2>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-paper-600 dark:text-paper-400">{t(label)}</dt>
            <dd className="tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
