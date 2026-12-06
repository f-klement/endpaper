import type { ReactNode } from "react";

import {
  OwnershipStatus,
  StocktakeMatch,
  type StocktakeCopyOut,
  type StocktakeReportOut,
} from "../../../api/generated/model";
import { Button, ErrorState } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import type { UseCopyLossResult } from "../../hooks";

/** The four lists of copies, in the order a librarian acts on them. */
type ListKey = "missing" | "unexpected" | "seen_while_out" | "on_loan";

const LISTS: {
  key: ListKey;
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
  /** Mark lost on the missing list and Found on a lost copy seen; absent but for an admin. */
  loss?: UseCopyLossResult;
}

/**
 * What a walk found, each kind in a list of its own (ticket 26).
 *
 * **Missing and unexpected are never merged**: one is a search, the other a
 * misfiling, and the unexpected list says where each copy is recorded so the
 * misfiling can be seen before it is filed here. Codes no copy carries are
 * listed as scanned; nothing is created from them.
 */
export default function Report({ report, fileHere, loss }: ReportProps) {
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
            list={key}
            loss={loss}
          >
            {key === "unexpected" && copies.length > 0 && fileHere?.(copies)}
          </CopyList>
        );
      })}
      {loss?.error != null && (
        <ErrorState error={loss.error} fallback={t("copyLoss.failed")} />
      )}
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
  list,
  loss,
  children,
}: {
  heading: string;
  copies: StocktakeCopyOut[];
  showShelf: boolean;
  list: ListKey;
  /** Mark lost and Found under each copy, where the screen offers them. */
  loss?: UseCopyLossResult;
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
            <CopyLine
              key={copy.book_id}
              copy={copy}
              showShelf={showShelf}
              list={list}
              loss={loss}
            />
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
  list,
  loss,
}: {
  copy: StocktakeCopyOut;
  showShelf: boolean;
  list: ListKey;
  loss?: UseCopyLossResult;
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
      {loss && <CopyVerb copy={copy} list={list} loss={loss} />}
    </li>
  );
}

/**
 * Mark lost on a missing copy, Found on a lost copy seen on the shelf, and
 * what was done once it is: a closed walk's lists are frozen and keep naming
 * the copy, so the line says it was dealt with rather than offering it again.
 */
function CopyVerb({
  copy,
  list,
  loss,
}: {
  copy: StocktakeCopyOut;
  list: ListKey;
  loss: UseCopyLossResult;
}) {
  const { t } = useTranslation();
  const settled = loss.settled.get(copy.book_id);
  if (settled !== undefined)
    return (
      <p className="text-sm">
        {t(
          settled === "lost" ? "stocktake.markedLost" : "stocktake.foundAgain",
        )}
      </p>
    );
  const verb = verbOn(copy, list);
  if (verb === null) return null;
  const act = verb === "lost" ? loss.markLost : loss.markFound;
  return (
    <Button
      size="sm"
      variant="secondary"
      className="mt-1"
      disabled={loss.busyIds.has(copy.book_id)}
      onClick={() => act(copy.book_id)}
    >
      {t(verb === "lost" ? "copyLoss.markLost" : "copyLoss.found")}
    </Button>
  );
}

/** Which mark a copy on this list takes, or null for none. */
function verbOn(
  copy: StocktakeCopyOut,
  list: ListKey,
): "lost" | "found" | null {
  if (list === "missing") return "lost";
  if (list === "unexpected" && copy.ownership === OwnershipStatus.lost)
    return "found";
  return null;
}
