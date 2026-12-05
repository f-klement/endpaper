/**
 * Filing copies on a shelf: the library's bulk shelf write on a location, and
 * a walk's own filing into the collection it walks, and nothing else.
 */

import { useBulkAction } from "../../../api/generated/endpoints/books/books";
import { useShelveIntoTheCollection } from "../../../api/generated/endpoints/stocktakes/stocktakes";
import { BulkAction } from "../../../api/generated/model";
import { useInvalidate } from "../../../api/invalidate";
import type { FilingTarget } from "../types";

/** The most copies one bulk write takes: `BulkRequest.book_ids`' cap. */
const BULK_MAX = 500;

export interface UseFileHereResult {
  file: (bookIds: number[], target: FilingTarget) => void;
  isFiling: boolean;
  error: unknown;
}

/**
 * File `bookIds` on `target`, then call `onFiled`.
 *
 * Past the bulk write's cap the first `BULK_MAX` are filed, and the report the
 * walk reads again still lists the rest under the same button.
 */
export function useFileHere(onFiled: () => void): UseFileHereResult {
  const invalidate = useInvalidate();
  const mutation = {
    onSuccess: () => {
      // A shelf write moves the shelf counts and every listing that shows one.
      invalidate.catalogue();
      onFiled();
    },
  };
  const shelving = useBulkAction({ mutation });
  const filing = useShelveIntoTheCollection({ mutation });
  return {
    file: (bookIds, target) => {
      const book_ids = bookIds.slice(0, BULK_MAX);
      if ("location" in target)
        shelving.mutate({
          data: {
            action: BulkAction.set_location,
            book_ids,
            value: target.location,
          },
        });
      else filing.mutate({ stocktakeId: target.walk, data: { book_ids } });
    },
    isFiling: shelving.isPending || filing.isPending,
    error: shelving.error ?? filing.error,
  };
}
