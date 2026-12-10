import { keepPreviousData, useQueryClient } from "@tanstack/react-query";

import {
  getReadReturnMappingsQueryKey,
  getReadReturnQueryKey,
  useEnterReturnFigure,
  useMapReturnCollection,
  useMarkReturnPlace,
  useReadReturn,
  useReadReturnMappings,
  useRemoveReturnFigure,
} from "../../api/generated/endpoints/statistics/statistics";
import type {
  DbsCategory,
  StatisticsReturnMappingsOut,
  StatisticsReturnOut,
} from "../../api/generated/model";
import { saveText } from "../../api/mutator";

export interface UseYearlyReturnResult {
  found: StatisticsReturnOut | undefined;
  isLoading: boolean;
  error: unknown;
  refetch: () => void;
  /** Type one line's value in, in the unit the server counts. */
  enter: (key: string, value: number) => void;
  /** Remove one line's typed value, so the computed one stands again. */
  remove: (key: string) => void;
  /** The last write's refusal, until another write. */
  refused: unknown;
  isSaving: boolean;
}

/**
 * One year's return and the writes to it. Each write answers the whole
 * return, since a value typed in moves every sum that reads it, and the
 * answer replaces the one shown. The last year stays up while the next loads.
 */
export function useYearlyReturn(year: number): UseYearlyReturnResult {
  const queryClient = useQueryClient();
  const query = useReadReturn(year, {
    query: { placeholderData: keepPreviousData },
  });
  const answered = {
    mutation: {
      onSuccess: (data: StatisticsReturnOut) =>
        queryClient.setQueryData(getReadReturnQueryKey(data.year), data),
    },
  };
  const enter = useEnterReturnFigure(answered);
  const remove = useRemoveReturnFigure(answered);
  const writes = [enter, remove];
  return {
    found: query.data,
    isLoading: query.isPending,
    error: query.error,
    refetch: () => void query.refetch(),
    enter: (key, value) => {
      remove.reset();
      enter.mutate({ year, key, data: { value } });
    },
    remove: (key) => {
      enter.reset();
      remove.mutate({ year, key });
    },
    refused: writes.find((write) => write.isError)?.error ?? null,
    isSaving: writes.some((write) => write.isPending),
  };
}

export interface UseReturnMappingsResult {
  mappings: StatisticsReturnMappingsOut | undefined;
  isLoading: boolean;
  error: unknown;
  mapCollection: (id: number, category: DbsCategory | null) => void;
  markPlace: (location: string, closed: boolean) => void;
  refused: unknown;
  isSaving: boolean;
}

/**
 * What the return sorts the stock by: each collection's DBS category and the
 * closed stacks. Each write answers the mappings, which replace the ones
 * shown, and marks every year's return stale, since the stock lines read them.
 */
export function useReturnMappings(): UseReturnMappingsResult {
  const queryClient = useQueryClient();
  const query = useReadReturnMappings();
  const mappingsKey = getReadReturnMappingsQueryKey()[0];
  const answered = {
    mutation: {
      onSuccess: (data: StatisticsReturnMappingsOut) => {
        queryClient.setQueryData(getReadReturnMappingsQueryKey(), data);
        void queryClient.invalidateQueries({
          predicate: ({ queryKey: [path] }) =>
            typeof path === "string" &&
            path !== mappingsKey &&
            path.startsWith(RETURN_PREFIX),
        });
      },
    },
  };
  const mapCollection = useMapReturnCollection(answered);
  const markPlace = useMarkReturnPlace(answered);
  const writes = [mapCollection, markPlace];
  return {
    mappings: query.data,
    isLoading: query.isPending,
    error: query.error,
    mapCollection: (id, category) => {
      markPlace.reset();
      mapCollection.mutate({ collectionId: id, data: { category } });
    },
    markPlace: (location, closed) => {
      mapCollection.reset();
      markPlace.mutate({ data: { location, closed } });
    },
    refused: writes.find((write) => write.isError)?.error ?? null,
    isSaving: writes.some((write) => write.isPending),
  };
}

/** What every year's return key starts with: the year follows it. */
const RETURN_PREFIX = getReadReturnQueryKey(0)[0].replace(/0$/, "");

/** Hand the return, written as CSV (`lib/csv.ts`), to the browser as a download. */
export function saveCsv(text: string, filename: string): void {
  saveText(text, filename, "text/csv;charset=utf-8");
}
