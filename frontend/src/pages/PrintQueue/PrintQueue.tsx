import {
  PrintJobState,
  PrintRole,
  type PrintJobOut,
} from "../../api/generated/model";
import { Button, ErrorState } from "../../components";
import { useTranslation, type MessageKey } from "../../i18n";
import { hourMinute, shortMonthDate } from "../../lib/date";
import { PRINT_ROLE_LABELS } from "../types";
import {
  SLIP_JOBS_MAX,
  useNoticePrint,
  usePrintQueue,
  useSlipPrint,
  type UseNoticePrintResult,
  type UsePrintQueueResult,
} from "./hooks";

const QUIET = "text-paper-600 dark:text-paper-400";

/** What each state says of a job: a waiting one is held for its batch (`printing.due`). */
const STATE_LABELS: Record<PrintJobState, MessageKey> = {
  [PrintJobState.waiting]: "print.queue.waiting",
  [PrintJobState.due]: "print.queue.due",
  [PrintJobState.claimed]: "print.queue.claimed",
  [PrintJobState.sent]: "print.queue.claimed",
};

/**
 * The print queue (route (a)), drawn beside the fetch inbox by a member's
 * route: each job waiting that this member may print, whether a printer has
 * claimed it, Mark as printed, the slips waiting printed as one PDF, and an
 * overdue notice job's letters for an admin.
 * Above them, per role with no printer online, how many things wait (Q123),
 * so the member knows the queue is theirs to print until one comes back.
 *
 * **Drawn only when there is something to say**: a job waiting, a failure, or
 * a mark that lost its race. A member with nothing queued sees no panel. No
 * job is rendered here: the sheet a job prints comes with its own door, and
 * the slips' and the notices' doors are the ones this panel calls.
 */
export default function PrintQueue() {
  return <Queue queue={usePrintQueue()} />;
}

function Queue({ queue }: { queue: UsePrintQueueResult }) {
  const { t } = useTranslation();
  const notices = useNoticePrint();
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
      {stranded(queue.jobs).map(({ role, items, line }) => (
        <p
          key={role}
          className="text-sm font-medium text-amber-800 dark:text-amber-300"
        >
          {t(line, { count: items, role: t(PRINT_ROLE_LABELS[role]) })}
        </p>
      ))}
      <SlipPrint jobs={queue.jobs} />
      <ul className="space-y-2">
        {queue.jobs.map((job) => (
          <JobRow
            key={job.id}
            job={job}
            busy={queue.pendingId === job.id}
            onPrinted={queue.markPrinted}
            notices={notices}
          />
        ))}
      </ul>
    </section>
  );
}

/**
 * Print slips: the slip jobs listed, oldest first and at most
 * `SLIP_JOBS_MAX` of them, as one PDF in the stack order, with the hint a
 * printer that delivers face down needs (sheet 1 comes out at the bottom).
 * Once the PDF is downloaded, one button marks those jobs printed, so the
 * next press prints only what is new. Drawn only while a slip job is listed.
 */
function SlipPrint({ jobs }: { jobs: PrintJobOut[] }) {
  const { t } = useTranslation();
  const slips = useSlipPrint();
  const waiting = jobs
    .filter((job) => job.role === PrintRole.pickup_slip)
    .map((job) => job.id);
  if (waiting.length === 0 && slips.printedIds.length === 0) return null;
  const ids = waiting.slice(0, SLIP_JOBS_MAX);
  return (
    <div className="space-y-1">
      {ids.length > 0 && (
        <Button
          size="sm"
          disabled={slips.isPrintingSlips}
          onClick={() => slips.printSlips(ids, t("print.slip.until"))}
        >
          {t("print.slip.print")}
        </Button>
      )}
      {slips.printedIds.length > 0 && (
        <Button
          size="sm"
          variant="secondary"
          disabled={slips.isMarkingSlips}
          onClick={slips.markSlipsPrinted}
        >
          {t("print.slip.markPrinted")}
        </Button>
      )}
      {waiting.length > SLIP_JOBS_MAX && (
        <p className={`text-xs ${QUIET}`}>
          {t("print.slip.oldestOnly", {
            max: SLIP_JOBS_MAX,
            total: waiting.length,
          })}
        </p>
      )}
      <p className={`text-xs ${QUIET}`}>{t("print.slip.faceDown")}</p>
      {slips.slipsError != null && (
        <ErrorState
          error={slips.slipsError}
          fallback={t("print.slip.printFailed")}
        />
      )}
      {slips.markSlipsError != null && (
        <ErrorState
          error={slips.markSlipsError}
          fallback={t("print.slip.markFailed")}
        />
      )}
    </div>
  );
}

/**
 * One job: its role, how much is in it, when it was queued, its claim, and
 * Mark as printed; on an overdue notice job, Print letters before it.
 */
function JobRow({
  job,
  busy,
  onPrinted,
  notices,
}: {
  job: PrintJobOut;
  busy: boolean;
  onPrinted: (jobId: number) => void;
  notices: UseNoticePrintResult;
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
          {t(STATE_LABELS[job.state])}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        {job.role === PrintRole.overdue_notice && (
          <NoticePrint jobId={job.id} notices={notices} />
        )}
        <Button
          size="sm"
          variant="secondary"
          disabled={busy}
          onClick={() => onPrinted(job.id)}
        >
          {t("print.queue.markPrinted")}
        </Button>
      </div>
      {notices.failedId === job.id && (
        <ErrorState
          error={notices.noticesError}
          fallback={t("print.notice.printFailed")}
        />
      )}
    </li>
  );
}

/**
 * Print letters, on an overdue notice job's row: the letters of that job
 * alone as one PDF, so the row's Mark as printed covers the paper it made.
 */
function NoticePrint({
  jobId,
  notices,
}: {
  jobId: number;
  notices: UseNoticePrintResult;
}) {
  const { t } = useTranslation();
  return (
    <Button
      size="sm"
      disabled={notices.printingId === jobId}
      onClick={() => notices.printNotices(jobId)}
    >
      {t("print.notice.print")}
    </Button>
  );
}

/** A role no printer online could print, and what its line says. */
interface Stranded {
  role: PrintRole;
  items: number;
  line: MessageKey;
}

/**
 * Each role no printer online could print, with how many things its stranded
 * jobs hold, in the order the queue lists them. The server says per job
 * whether it is stranded (`printing.stranded`), the count the staff channels
 * are told, so a role printed by hand by choice and a job held for its batch
 * raise no line.
 */
function stranded(jobs: readonly PrintJobOut[]): Stranded[] {
  const items = new Map<PrintRole, number>();
  for (const job of jobs) {
    if (job.stranded)
      items.set(job.role, (items.get(job.role) ?? 0) + job.items);
  }
  return [...items].map(([role, count]) => ({
    role,
    items: count,
    line: count === 1 ? "print.queue.strandedOne" : "print.queue.stranded",
  }));
}
