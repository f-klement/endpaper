/**
 * Data for maintenance: what a scanned code resolves to, the reports
 * patrons sent about records (ticket 887), and the titles they suggest the
 * library buy (ticket 879).
 */

import { useQueryClient } from "@tanstack/react-query";

import { useLibraryMode, usePurchaseSuggestionsTaken } from "../../app/hooks";
import { useGetScannedCopies } from "../../api/generated/endpoints/books/books";
import {
  getListRecordReportsQueryKey,
  useFinishRecordReport,
  useListRecordReports,
} from "../../api/generated/endpoints/record-reports/record-reports";
import {
  getListPurchaseSuggestionsQueryKey,
  useDecidePurchaseSuggestion,
  useListPurchaseSuggestions,
} from "../../api/generated/endpoints/purchase-suggestions/purchase-suggestions";
import type {
  DeskCopyOut,
  RecordReportOut,
  SuggestionDecisionInState,
  SuggestionOut,
} from "../../api/generated/model";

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

export interface UseRecordReportsResult {
  /** Oldest first, as the server sends them; empty outside library mode. */
  reports: RecordReportOut[];
  error: unknown;
  /** Mark one report done, which deletes it (Q357). */
  finish: (reportId: number) => void;
  /** The report whose Done is in flight, or `null`. */
  finishing: number | null;
  finishFailed: boolean;
}

/**
 * What patrons reported about records, for the list under the scan field.
 * **Asked only in library mode**, since the route answers 404 in a household.
 * Done rereads the list, which is the only place a report shows (Q357), even
 * when it fails: a 404 means another member cleared the report already.
 */
export function useRecordReports(): UseRecordReportsResult {
  const libraryMode = useLibraryMode();
  const queryClient = useQueryClient();
  const query = useListRecordReports({ query: { enabled: libraryMode } });
  const finishing = useFinishRecordReport({
    mutation: {
      onSettled: () =>
        queryClient.invalidateQueries({
          queryKey: getListRecordReportsQueryKey(),
        }),
    },
  });
  const reports = libraryMode ? (query.data ?? []) : [];
  return {
    reports,
    error: libraryMode ? query.error : null,
    finish: (reportId) => finishing.mutate({ reportId }),
    finishing: reportInFlight(finishing),
    finishFailed: refusedStillListed(finishing, reports),
  };
}

type Finishing = ReturnType<typeof useFinishRecordReport>;

/** The report whose Done is in flight, or `null`. */
function reportInFlight(finishing: Finishing): number | null {
  return finishing.isPending ? finishing.variables.reportId : null;
}

/**
 * Whether Done was refused on a report the list still shows. Once the reread
 * drops it (a 404, cleared by another member), a "try again" names a row that
 * is gone.
 */
function refusedStillListed(
  finishing: Finishing,
  reports: RecordReportOut[],
): boolean {
  if (!finishing.isError) return false;
  const refused = finishing.variables.reportId;
  return reports.some((report) => report.id === refused);
}

export interface UsePurchaseSuggestionsResult {
  /** Those waiting on staff, oldest first, as the server sends them; empty while not taken. */
  suggestions: SuggestionOut[];
  error: unknown;
  /** Accept, order or decline one; the list is asked again on any answer. */
  decide: (suggestionId: number, state: SuggestionDecisionInState) => void;
  /** The suggestion a decision is out for, or `null`. */
  deciding: number | null;
  decideFailed: boolean;
}

/**
 * Patrons' suggestions of a title to buy (ticket 879), for the list under the
 * reports. **Asked only while suggestions are taken**, since the route
 * answers 404 otherwise. A decision rereads the list, which drops an ordered
 * or declined one.
 */
export function usePurchaseSuggestions(): UsePurchaseSuggestionsResult {
  const taken = usePurchaseSuggestionsTaken();
  const queryClient = useQueryClient();
  const query = useListPurchaseSuggestions({
    query: { enabled: taken, retry: false },
  });
  const deciding = useDecidePurchaseSuggestion({
    mutation: {
      onSettled: () =>
        queryClient.invalidateQueries({
          queryKey: getListPurchaseSuggestionsQueryKey(),
        }),
    },
  });
  return {
    suggestions: taken ? (query.data ?? []) : [],
    error: taken ? query.error : null,
    decide: (suggestionId, state) =>
      deciding.mutate({ suggestionId, data: { state } }),
    deciding: deciding.isPending ? deciding.variables.suggestionId : null,
    decideFailed: deciding.isError,
  };
}
