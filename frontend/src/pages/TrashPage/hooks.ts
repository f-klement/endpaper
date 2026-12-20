/**
 * The trash page's whole contact with the API.
 *
 * Deleting is reversible now, so this is where a book goes to be put back or
 * finished off. The two verbs are deliberately different weights: restoring is
 * one tap, deleting for good asks first, because that one really is final.
 */

import { useMutation } from "@tanstack/react-query";

import {
  emptyTrash,
  getPurgeBookMutationOptions,
  getRestoreBookMutationOptions,
  useListTrash,
} from "../../api/generated/endpoints/books/books";
import type { BookOut, PageBookOut } from "../../api/generated/model";
import { useInvalidate } from "../../api/invalidate";
import { useToast } from "../../app/toast";
import { useTranslation } from "../../i18n";
import { useRowWrite } from "../hooks";

/** Rows per request. The trash is read top-down. */
export const PAGE_SIZE = 50;

/** What the list reads before its first page has arrived. */
const NO_ROWS: Pick<PageBookOut, "items" | "total"> = { items: [], total: 0 };

export interface UseTrashResult {
  books: BookOut[];
  total: number;
  isLoading: boolean;
  error: unknown;
  refetch: () => void;

  restore: (bookId: number) => void;
  purge: (bookId: number) => void;
  empty: () => void;
  /**
   * Every book with a put back or a delete still out, so each such row shows
   * it and refuses a second press until that write answers.
   */
  busyIds: ReadonlySet<number>;
  isEmptying: boolean;
}

/**
 * Empty the trash a step at a time, as the server answers `truncated` while
 * Books the caller may destroy are left (a withdrawn vendor set can fill it
 * with thousands), and count every step's purge so the toast says what the
 * one press destroyed. Each step waits on the one before, since a step starts
 * on what the last one left. A truncated step that purged nothing stops the
 * walk rather than asking forever, should the server ever answer one.
 */
async function emptyInSteps(purgedBefore = 0): Promise<number> {
  const step = await emptyTrash();
  const purged = purgedBefore + step.purged;
  return step.truncated && step.purged > 0 ? emptyInSteps(purged) : purged;
}

export function useTrash(): UseTrashResult {
  const invalidate = useInvalidate();
  const toast = useToast();
  const { t } = useTranslation();

  const trash = useListTrash({ page_size: PAGE_SIZE });

  // Every one of these moves a book between two lists and changes counts and
  // statistics, so the catalogue is dropped rather than patched by hand. Not
  // the accounts or the settings: emptying the trash cannot touch either.
  const refresh = () => invalidate.catalogue();

  // One failure slot each, so pressing one verb leaves the other's failure on
  // screen, as reading each hook's own `error` did.
  const restore = useRowWrite(getRestoreBookMutationOptions, "bookId", () => {
    refresh();
    toast.show({ message: t("trash.restored") });
  });
  const purge = useRowWrite(getPurgeBookMutationOptions, "bookId", refresh);
  const empty = useMutation({
    mutationFn: () => emptyInSteps(),
    onSuccess: (purged) => {
      toast.show({ message: t("trash.emptied", { count: purged }) });
    },
    // Settled, not succeeded: a step that fails after others committed has
    // still destroyed what they purged, and the list must stop showing it.
    onSettled: refresh,
  });
  const busyIds = new Set([...restore.pendingRows, ...purge.pendingRows]);
  const page = trash.data ?? NO_ROWS;

  return {
    books: page.items,
    total: page.total,
    isLoading: trash.isPending,
    error: trash.error ?? restore.error ?? purge.error ?? empty.error,
    refetch: () => void trash.refetch(),

    restore: (bookId) => restore.mutate({ bookId }),
    purge: (bookId) => purge.mutate({ bookId }),
    empty: () => empty.mutate(),
    busyIds,
    isEmptying: empty.isPending,
  };
}
