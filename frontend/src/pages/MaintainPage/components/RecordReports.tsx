import { Link } from "react-router-dom";

import type { RecordReportOut } from "../../../api/generated/model";
import { Button, ErrorState } from "../../../components";
import { useTranslation } from "../../../i18n";
import { shortMonthDate } from "../../../lib/date";
import type { UseRecordReportsResult } from "../hooks";

const QUIET = "text-paper-600 dark:text-paper-400";

/**
 * What patrons reported about records (ticket 887), oldest first, under the
 * scan field: the report waits beside the work it asks for (Q357). Each opens
 * its copy in maintenance, and Done deletes it. Nothing at all while there is
 * none, so a household or an empty list draws no heading.
 */
export default function RecordReports({
  reports,
  error,
  finish,
  finishing,
  finishFailed,
  maintainHref,
}: UseRecordReportsResult & { maintainHref: (bookId: number) => string }) {
  const { t } = useTranslation();
  if (error)
    return <ErrorState error={error} fallback={t("maintain.reports.failed")} />;
  if (reports.length === 0) return null;
  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold">{t("maintain.reports.title")}</h2>
      {finishFailed && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {t("maintain.reports.doneFailed")}
        </p>
      )}
      <ul className="space-y-2">
        {reports.map((report) => (
          <ReportRow
            key={report.id}
            report={report}
            href={maintainHref(report.book_id)}
            busy={finishing === report.id}
            onDone={() => finish(report.id)}
          />
        ))}
      </ul>
    </section>
  );
}

/**
 * One report: the record, what the patron said, and who said it. **The card is
 * drawn as the server sends it**: its last four for a member, whole for an
 * admin (Q358), as the fetch inbox draws it.
 */
function ReportRow({
  report,
  href,
  busy,
  onDone,
}: {
  report: RecordReportOut;
  href: string;
  busy: boolean;
  onDone: () => void;
}) {
  const { t, locale } = useTranslation();
  const names = [report.surname, report.given_names].filter(Boolean).join(", ");
  const card =
    report.card_number != null
      ? t("pickups.card", { card: report.card_number })
      : t("pickups.cardEnding", { digits: report.card_last_four });
  return (
    <li className="space-y-2 rounded-xl border border-paper-200 p-3 dark:border-paper-800">
      <p className="font-medium">
        <Link to={href} className="underline">
          {report.title}
        </Link>
        {report.author && (
          <span className={`font-normal ${QUIET}`}> · {report.author}</span>
        )}
      </p>
      <p className="whitespace-pre-line text-sm">{report.body}</p>
      <p className={`text-sm ${QUIET}`}>
        {names} · {card} · {shortMonthDate(report.reported_at, locale)}
      </p>
      <Button size="sm" variant="secondary" disabled={busy} onClick={onDone}>
        {t("maintain.reports.done")}
      </Button>
    </li>
  );
}
