/** Data for the print queue panel (route (a)): the jobs, marking one printed, and the slips PDF. */

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  getListPrintJobsQueryKey,
  getNoticesPdfUrl,
  getSlipsPdfUrl,
  useListPrintJobs,
  useMarkPrintJobPrinted,
  useMarkSlipsPrinted,
} from "../../api/generated/endpoints/printing/printing";
import type {
  NoticesPdfIn,
  PrintJobOut,
  SlipsPdfIn,
} from "../../api/generated/model";
import { ApiError, downloadFile } from "../../api/mutator";
import { PICKUP_POLL_MS } from "../../app/hooks";

export interface UsePrintQueueResult {
  /** The unsent jobs this member may print by hand, oldest first. */
  jobs: PrintJobOut[];
  isLoading: boolean;
  error: unknown;
  markPrinted: (jobId: number) => void;
  /** The job a Mark as printed is on its way for, so its button waits. */
  pendingId: number | null;
  /**
   * The job a Mark as printed found gone: another member or a printer sent it
   * first, or nothing in it is left to print. The server's 404, said as a lost
   * race rather than as a failure, since the paper is already out.
   */
  goneId: number | null;
  /** Any other failure of the last Mark as printed. */
  actionError: unknown;
}

/**
 * The print queue by hand (route (a)): the jobs the member's own session may
 * print, and marking one printed. **Never a station's**: the doors carry no
 * station mark, so the panel is drawn only in a member's session.
 *
 * Polled with the inbox, since a pickup asked for elsewhere queues a slip, and
 * asked again after every mark, whichever way it answered: a refusal means the
 * list on screen is stale.
 */
export function usePrintQueue(): UsePrintQueueResult {
  const queryClient = useQueryClient();
  const list = useListPrintJobs({
    query: { refetchInterval: PICKUP_POLL_MS },
  });
  const marking = useMarkPrintJobPrinted({
    mutation: {
      onSettled: () =>
        void queryClient.invalidateQueries({
          queryKey: getListPrintJobsQueryKey(),
        }),
    },
  });
  return {
    jobs: list.data ?? [],
    isLoading: list.isLoading,
    error: list.error,
    markPrinted: (jobId) => {
      marking.reset();
      marking.mutate({ jobId });
    },
    ...markingOutcome(marking),
  };
}

/** What the last Mark as printed says: the job in flight, the one found gone, any other failure. */
function markingOutcome(marking: {
  isPending: boolean;
  variables?: { jobId: number };
  error: unknown;
}): Pick<UsePrintQueueResult, "pendingId" | "goneId" | "actionError"> {
  const jobId = marking.variables?.jobId ?? null;
  const wasGone = gone(marking.error);
  return {
    pendingId: marking.isPending ? jobId : null,
    goneId: wasGone ? jobId : null,
    actionError: wasGone ? null : marking.error,
  };
}

/**
 * The most slip jobs one PDF prints: the server's `SLIP_JOBS_MAX`, the
 * `maxItems` of `SlipsPdfIn.job_ids`. More would be refused whole with a 422.
 */
export const SLIP_JOBS_MAX = 200;

/** The slip jobs of the queue printed by hand as one PDF, in the stack order. */
export interface UseSlipPrintResult {
  /** Fetches the PDF of `jobIds` and hands it to the browser as a download. */
  printSlips: (jobIds: number[], untilCaption: string) => void;
  isPrintingSlips: boolean;
  /** The last PDF's failure: none printable (404) or none drawable (409). */
  slipsError: unknown;
  /** The jobs of the last PDF downloaded, until they are marked printed or gone. */
  printedIds: number[];
  /** Marks the slips that PDF drew printed, once the member says the paper came out. */
  markSlipsPrinted: () => void;
  isMarkingSlips: boolean;
  /** The last mark's failure; none where its jobs were gone (404). */
  markSlipsError: unknown;
}

/**
 * The slips' PDF (`POST /api/print/slips/pdf`). **A download, never a tab**,
 * for the reason `useLabelFile` gives. Printing marks nothing, since only the
 * member knows the paper came out; once a PDF is downloaded its jobs are kept
 * so one confirmation marks them all (`POST /api/print/slips/printed`), and
 * the next press does not print them again. The mark is sent the PDF's own
 * body, so the server redraws the same plan and marks only the jobs it drew
 * whole. A 404 means every job was marked meanwhile, so the button goes too.
 */
export function useSlipPrint(): UseSlipPrintResult {
  const queryClient = useQueryClient();
  const [isPrintingSlips, setIsPrintingSlips] = useState(false);
  const [slipsError, setSlipsError] = useState<unknown>(null);
  const [printed, setPrinted] = useState<SlipsPdfIn | null>(null);
  const marking = useMarkSlipsPrinted({
    mutation: {
      onSuccess: () => setPrinted(null),
      onError: (error) => {
        if (gone(error)) setPrinted(null);
      },
      onSettled: () =>
        void queryClient.invalidateQueries({
          queryKey: getListPrintJobsQueryKey(),
        }),
    },
  });
  return {
    printSlips: (jobIds, untilCaption) => {
      const body: SlipsPdfIn = {
        job_ids: jobIds,
        until_caption: untilCaption,
      };
      setIsPrintingSlips(true);
      setSlipsError(null);
      setPrinted(null);
      marking.reset();
      downloadFile(getSlipsPdfUrl(), "endpaper-slips.pdf", body)
        .then(() => setPrinted(body))
        .catch(setSlipsError)
        .finally(() => setIsPrintingSlips(false));
    },
    isPrintingSlips,
    slipsError,
    printedIds: printed?.job_ids ?? [],
    markSlipsPrinted: () => {
      if (printed) marking.mutate({ data: printed });
    },
    isMarkingSlips: marking.isPending,
    markSlipsError: gone(marking.error) ? null : marking.error,
  };
}

/** Why the letters of one notice job did not come. */
interface NoticeFailure {
  jobId: number;
  error: unknown;
}

/** One overdue notice job printed by hand as letters, one per patron. */
export interface UseNoticePrintResult {
  /** Fetches the letters of one notice job and hands them to the browser as a download. */
  printNotices: (jobId: number) => void;
  /** The notice job whose letters are on their way, so its button waits. */
  printingId: number | null;
  /** The job the last PDF failed for, and why: gone (404) or nothing overdue now (409). */
  failedId: number | null;
  noticesError: unknown;
}

/**
 * The overdue notices' letters (`POST /api/print/notices/pdf`), one notice job
 * at a time, so each row's Mark as printed covers exactly the paper its own
 * button made. **A download, never a tab**, for the reason `useLabelFile`
 * gives. Printing marks nothing: the row's Mark as printed does, once the
 * admin has the letters in hand.
 */
export function useNoticePrint(): UseNoticePrintResult {
  const [printingId, setPrintingId] = useState<number | null>(null);
  const [failure, setFailure] = useState<NoticeFailure | null>(null);
  return {
    printNotices: (jobId) => {
      const body: NoticesPdfIn = { job_ids: [jobId] };
      setPrintingId(jobId);
      setFailure(null);
      downloadFile(getNoticesPdfUrl(), "endpaper-overdue-notices.pdf", body)
        .catch((error: unknown) => setFailure({ jobId, error }))
        .finally(() => setPrintingId(null));
    },
    printingId,
    failedId: failure?.jobId ?? null,
    noticesError: failure?.error ?? null,
  };
}

/** The server's 404: none of the jobs is left for the caller to mark. */
function gone(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}
