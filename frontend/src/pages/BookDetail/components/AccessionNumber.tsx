import { useTranslation } from "../../../i18n";
import { longMonthDate } from "../../../lib/date";

interface AccessionNumberProps {
  accession: string | null | undefined;
  existingNumber?: string | null;
  /** When a stocktake that saw this copy last closed (ticket 866). */
  lastSeenAt?: string | null;
}

/**
 * The copy's accession number, large, so it can be pencilled inside the cover
 * before any label exists (owner, Q43), and beside it at normal size the
 * number the copy already carried, which a scan reads too (Q44), and when a
 * stocktake last saw it (ticket 866). Drawn in library mode only: a household
 * reads both numbers among the copy's details at normal size (`CopyPanel`,
 * Q46). Outside every section, because a folded section would hide it from
 * the person holding the book and the pencil.
 */
export default function AccessionNumber({
  accession,
  existingNumber,
  lastSeenAt,
}: AccessionNumberProps) {
  const { t, locale } = useTranslation();
  if (!accession && !existingNumber) return null;
  return (
    <section
      aria-label={t(accession ? "accession.label" : "copy.existingNumber")}
      className="rounded-lg border border-paper-200 px-4 py-3 dark:border-paper-700"
    >
      {accession && (
        <>
          <p className="text-xs font-medium text-paper-600 dark:text-paper-400">
            {t("accession.label")}
          </p>
          <p className="font-mono text-3xl tracking-wider tabular-nums text-paper-900 dark:text-paper-50">
            {accession}
          </p>
          <p className="mt-1 text-xs text-paper-600 dark:text-paper-400">
            {t("accession.pencil")}
          </p>
        </>
      )}
      {existingNumber && (
        <dl className="mt-1 flex gap-2 text-sm first:mt-0">
          <dt className="font-medium text-paper-700 dark:text-paper-200">
            {t("copy.existingNumber")}
          </dt>
          <dd className="font-mono text-paper-800 dark:text-paper-100">
            {existingNumber}
          </dd>
        </dl>
      )}
      {lastSeenAt && (
        <p className="mt-1 text-sm text-paper-700 dark:text-paper-200">
          {t("accession.lastSeen", {
            date: longMonthDate(lastSeenAt, locale),
          })}
        </p>
      )}
    </section>
  );
}
