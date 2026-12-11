/** Data for the print queue panel (route (a)): the jobs and marking one printed. */

import { useQueryClient } from "@tanstack/react-query";

import {
  getListPrintJobsQueryKey,
  useListPrintJobs,
  useMarkPrintJobPrinted,
} from "../../api/generated/endpoints/printing/printing";
import type { PrintJobOut } from "../../api/generated/model";
import { ApiError } from "../../api/mutator";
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
  const gone =
    marking.error instanceof ApiError && marking.error.status === 404;
  return {
    pendingId: marking.isPending ? jobId : null,
    goneId: gone ? jobId : null,
    actionError: gone ? null : marking.error,
  };
}
