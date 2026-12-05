import type { ReactNode } from "react";

import {
  StocktakeMatch,
  type StocktakeCopyOut,
  type StocktakeReportOut,
} from "../../../api/generated/model";
import { useTranslation, type MessageKey } from "../../../i18n";

/** The four lists of copies, in the order a librarian acts on them. */
const LISTS: {
  key: "missing" | "unexpected" | "seen_while_out" | "on_loan";
  heading: MessageKey;
}[] = [
  { key: "missing", heading: "stocktake.list.missing" },
  { key: "unexpected", heading: "stocktake.list.unexpected" },
  { key: "seen_while_out", heading: "stocktake.list.seenWhileOut" },
  { key: "on_loan", heading: "stocktake.list.onLoan" },
];

interface ReportProps {
  report: StocktakeReportOut;
  /** Drawn under the unexpected list when it has copies; nothing on a station. */
  fileHere?: (copies: StocktakeCopyOut[]) => ReactNode;
}

/**
 * What a walk found, each kind in a list of its own (ticket 26).
 *
 * **Missing and unexpected are never merged**: one is a search, the other a
 * misfiling, and the unexpected list says where each copy is recorded so the
 * misfiling can be seen before it is filed here. Codes no copy carries are
 * listed as scanned; nothing is created from them.
 */
export default function Report({ report, fileHere }: ReportProps) {
  const { t } = useTranslation();
  return (
    <div className="space-y-4">
      {LISTS.map(({ key, heading }) => {
        const copies = report[key];
        return (
          <CopyList
            key={key}
            heading={t(heading)}
            copies={copies}
            showShelf={key === "unexpected"}
          >
            {key === "unexpected" && copies.length > 0 && fileHere?.(copies)}
          </CopyList>
        );
      })}
      <section aria-label={t("stocktake.list.unknown")} className="space-y-1">
        <h2 className="text-lg font-medium">
          {t("stocktake.list.unknown")} ({report.unknown.length})
        </h2>
        {report.unknown.length === 0 ? (
          <p className="text-sm">{t("stocktake.none")}</p>
        ) : (
          <ul className="list-disc pl-5 font-mono text-sm">
            {occurrences(report.unknown).map(([key, code]) => (
              <li key={key}>{code}</li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

/**
 * Each code with a key naming which of its repeats it is: an unknown code
 * scanned twice is listed twice, so the code alone is no key, and the nth
 * repeat stays the nth as later scans are appended.
 */
function occurrences(codes: string[]): [string, string][] {
  const seen = new Map<string, number>();
  return codes.map((code) => {
    const nth = (seen.get(code) ?? 0) + 1;
    seen.set(code, nth);
    return [`${code}#${String(nth)}`, code];
  });
}

function CopyList({
  heading,
  copies,
  showShelf,
  children,
}: {
  heading: string;
  copies: StocktakeCopyOut[];
  showShelf: boolean;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <section aria-label={heading} className="space-y-1">
      <h2 className="text-lg font-medium">
        {heading} ({copies.length})
      </h2>
      {copies.length === 0 ? (
        <p className="text-sm">{t("stocktake.none")}</p>
      ) : (
        <ul className="divide-y divide-paper-100 dark:divide-paper-800">
          {copies.map((copy) => (
            <CopyLine key={copy.book_id} copy={copy} showShelf={showShelf} />
          ))}
        </ul>
      )}
      {children}
    </section>
  );
}

function CopyLine({
  copy,
  showShelf,
}: {
  copy: StocktakeCopyOut;
  showShelf: boolean;
}) {
  const { t } = useTranslation();
  const code = copy.accession ?? copy.isbn;
  return (
    <li className="py-1">
      <p className="font-medium">{copy.title}</p>
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {[copy.author, code].filter(Boolean).join(" · ")}
      </p>
      {copy.matched_by === StocktakeMatch.search && (
        <p className="text-sm">{t("stocktake.foundBySearch")}</p>
      )}
      {showShelf && (
        <p className="text-sm">
          {copy.location
            ? t("stocktake.shelvedAt", { location: copy.location })
            : t("stocktake.noShelf")}
        </p>
      )}
    </li>
  );
}
