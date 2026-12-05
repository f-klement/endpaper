/**
 * Data for maintenance: what a scanned code resolves to, and nothing else.
 */

import { useGetScannedCopies } from "../../api/generated/endpoints/books/books";
import type { DeskCopyOut } from "../../api/generated/model";

export interface UseScannedCopiesResult {
  /** The copies the code names that this member may see; undefined until answered. */
  copies: DeskCopyOut[] | undefined;
  error: unknown;
  isLoading: boolean;
}

/** The copies `code` names, or nothing asked while there is no code. */
export function useScannedCopies(code: string | null): UseScannedCopiesResult {
  const query = useGetScannedCopies(
    { code: code ?? "" },
    { query: { enabled: code !== null } },
  );
  return {
    copies: code === null ? undefined : query.data,
    error: query.error,
    isLoading: code !== null && query.isLoading,
  };
}
