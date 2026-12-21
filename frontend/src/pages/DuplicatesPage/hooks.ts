/**
 * Finding duplicate entries and folding them together.
 *
 * Detection is a suggestion, not a verdict: matching is deliberately lossy, so
 * a person picks which entry survives and the merge only happens on confirm.
 */

import {
  useListDuplicates,
  useMergeBooks,
  useRelinkCopy,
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

/**
 * The refusals a move words itself; `PRIVATE_TITLE` and `RECORD_SET_BOOK` in
 * `backend/routers/books.py`. The report never offers a vendor's ebook, so
 * the second is met only where one arrived while the page was open.
 */
const MOVE_REFUSALS: Record<string, MessageKey> = {
  private_title: "duplicates.refused.privateTitle",
  record_set_book: "duplicates.refused.setBook",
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

  /** Move one copy onto the title `targetId` is a copy of. */
  relink: (copyId: number, targetId: number) => void;
  isRelinking: boolean;
  relinkError: unknown;
  hasRelinked: boolean;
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

  const relink = useRelinkCopy({
    mutation: {
      // The whole cache for the reason a merge takes it: a move that empties
      // its title deletes that title and moves its holds and list entries
      // onto the target, and the response names only the copy.
      onSuccess: () => invalidate.everything(),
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

    relink: (copyId, targetId) =>
      relink.mutate({ bookId: copyId, data: { target_id: targetId } }),
    isRelinking: relink.isPending,
    relinkError: inReadersWords(relink.error, t, MOVE_REFUSALS),
    hasRelinked: relink.isSuccess,
  };
}
