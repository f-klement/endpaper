/**
 * Finding duplicate entries and folding them together.
 *
 * Detection is a suggestion, not a verdict: matching is deliberately lossy, so
 * a person picks which entry survives and the merge only happens on confirm.
 */

import {
  useListDuplicates,
  useMergeBooks,
} from "../../api/generated/endpoints/books/books";
import type { DuplicateGroup } from "../../api/generated/model";
import { useInvalidate } from "../../api/invalidate";
import { ApiError } from "../../api/mutator";
import { useTranslation, type MessageKey } from "../../i18n";
import { COPY_ON_LOAN, inReadersWords } from "../refusals";

/**
 * The refusals this page words itself. A copy lent while the page was open is
 * the one a merge can still meet: the report never offers a lent copy as a
 * loser.
 */
const REFUSALS: Record<string, MessageKey> = {
  [COPY_ON_LOAN]: "duplicates.refused.onLoan",
};

export interface UseDuplicatesResult {
  groups: DuplicateGroup[];
  /**
   * Groups the scan found, which is not the number of groups above.
   *
   * The server caps how many books one answer carries, so a library where an
   * import ran twice is told the size of what happened instead of being
   * handed it.
   */
  totalGroups: number;
  isLoading: boolean;
  error: unknown;
  refetch: () => void;

  merge: (bookIds: number[], keepId: number) => void;
  isMerging: boolean;
  mergeError: unknown;
  hasMerged: boolean;
}

export function useDuplicates(): UseDuplicatesResult {
  const invalidate = useInvalidate();
  const { t } = useTranslation();
  const query = useListDuplicates({ query: { retry: false } });

  const merge = useMergeBooks({
    mutation: {
      onSuccess: () => {
        // One of the two writes that earns the whole cache. A merge deletes
        // rows and moves notes, loans, quotes and reading statuses between
        // books, and the response says which book survived but not which
        // children moved, so there is nothing narrower to name. This page
        // holds one query, so the cost is the shell and no more.
        invalidate.everything();
      },
      // Read again, the report marks the copy that went out, which is how the
      // refusal names it.
      onError: (error) => {
        if (error instanceof ApiError && error.code === COPY_ON_LOAN)
          void query.refetch();
      },
    },
  });

  return {
    groups: query.data?.groups ?? [],
    totalGroups: query.data?.total_groups ?? 0,
    isLoading: query.isPending,
    error: query.error,
    refetch: () => void query.refetch(),

    merge: (bookIds, keepId) =>
      merge.mutate({ data: { book_ids: bookIds, keep_id: keepId } }),
    isMerging: merge.isPending,
    mergeError: inReadersWords(merge.error, t, REFUSALS),
    hasMerged: merge.isSuccess,
  };
}
