import { PrintJobState, type PrintJobOut } from "../../api/generated/model";
import { Button, ErrorState } from "../../components";
import { useTranslation } from "../../i18n";
import { hourMinute, shortMonthDate } from "../../lib/date";
import { PRINT_ROLE_LABELS } from "../types";
import { usePrintQueue, type UsePrintQueueResult } from "./hooks";

const QUIET = "text-paper-600 dark:text-paper-400";

/**
 * The print queue (route (a)), drawn beside the fetch inbox by a member's
 * route: each job waiting that this member may print, whether a printer has
 * claimed it, and Mark as printed.
 *
 * **Drawn only when there is something to say**: a job waiting, a failure, or
 * a mark that lost its race. A member with nothing queued sees no panel. No
 * job is rendered here: the sheet a job prints comes with its own door.
 */
export default function PrintQueue() {
  return <Queue queue={usePrintQueue()} />;
}

function Queue({ queue }: { queue: UsePrintQueueResult }) {
  const { t } = useTranslation();
  const said = queue.error != null || queue.actionError != null;
  if (queue.jobs.length === 0 && !said && queue.goneId === null) return null;
  return (
    <section
      aria-labelledby="print-queue-title"
      className="space-y-2 border-t border-paper-200 pt-4 dark:border-paper-800"
    >
      <h2 id="print-queue-title" className="text-lg font-semibold">
        {t("print.queue.title")}
      </h2>
      {queue.error != null && (
        <ErrorState
          error={queue.error}
          fallback={t("print.queue.loadFailed")}
        />
      )}
      {queue.actionError != null && (
        <ErrorState
          error={queue.actionError}
          fallback={t("print.queue.markFailed")}
        />
      )}
      {queue.goneId !== null && (
        <p role="status" className="text-sm text-paper-700 dark:text-paper-200">
          {t("print.queue.gone")}
        </p>
      )}
      <ul className="space-y-2">
        {queue.jobs.map((job) => (
          <JobRow
            key={job.id}
            job={job}
            busy={queue.pendingId === job.id}
            onPrinted={queue.markPrinted}
          />
        ))}
      </ul>
    </section>
  );
}

/** One job: its role, how much is in it, when it was queued, its claim, and Mark as printed. */
function JobRow({
  job,
  busy,
  onPrinted,
}: {
  job: PrintJobOut;
  busy: boolean;
  onPrinted: (jobId: number) => void;
}) {
  const { t, locale } = useTranslation();
  const role = t(PRINT_ROLE_LABELS[job.role]);
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-paper-200 p-3 dark:border-paper-800">
      <div>
        <p className="font-medium">
          {role}
          <span className={`font-normal ${QUIET}`}>
            {" · "}
            {job.items === 1
              ? t("print.queue.itemsOne")
              : t("print.queue.items", { count: job.items })}
          </span>
        </p>
        <p className={`text-xs ${QUIET}`}>
          {t("print.queue.queuedAt", {
            date: shortMonthDate(job.queued_at, locale),
            time: hourMinute(job.queued_at, locale),
          })}
          {" · "}
          {job.state === PrintJobState.claimed
            ? t("print.queue.claimed")
            : t("print.queue.due")}
        </p>
      </div>
      <Button
        size="sm"
        variant="secondary"
        disabled={busy}
        onClick={() => onPrinted(job.id)}
      >
        {t("print.queue.markPrinted")}
      </Button>
    </li>
  );
}
