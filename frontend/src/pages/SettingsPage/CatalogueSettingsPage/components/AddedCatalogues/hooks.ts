import { type QueryClient, useQueryClient } from "@tanstack/react-query";

import {
  getGetCatalogueHistoryQueryKey,
  getListAddedCataloguesQueryKey,
  useAddCatalogue,
  useListAddedCatalogues,
  useRemoveCatalogue,
  useSwitchCatalogue,
} from "../../../../../api/generated/endpoints/settings/settings";
import type {
  AddedCatalogueIn,
  AddedCatalogueOut,
} from "../../../../../api/generated/model";
import { ApiError } from "../../../../../api/mutator";

export interface UseAddedCataloguesResult {
  /**
   * Every typed catalogue, oldest first; undefined while loading and while the
   * server does not offer them.
   */
  catalogues: AddedCatalogueOut[] | undefined;
  setEnabled: (key: string, enabled: boolean) => void;
  remove: (key: string) => void;
  isWorking: boolean;
  /** Never the 404 that says the routes are not offered: that is no error. */
  error: unknown;
}

/**
 * The typed catalogues, switching one on or off, and removing one.
 *
 * **A 404 on the list is the server saying it offers none**, while the
 * deployment flag or library mode is off, so it is dropped here rather than
 * shown: the routes answer as if this build had none.
 */
export function useAddedCatalogues(): UseAddedCataloguesResult {
  const queryClient = useQueryClient();
  const query = useListAddedCatalogues({ query: { retry: false } });
  const listed = getListAddedCataloguesQueryKey();

  // Each write answers with what it changed, so the cache is edited in place.
  const switched = useSwitchCatalogue({
    mutation: {
      onSuccess: (row) => {
        queryClient.setQueryData<AddedCatalogueOut[]>(listed, (rows) =>
          rows?.map((one) => (one.key === row.key ? row : one)),
        );
        dropTheHistory(queryClient);
      },
    },
  });
  const removed = useRemoveCatalogue({
    mutation: {
      onSuccess: (_, { key }) => {
        queryClient.setQueryData<AddedCatalogueOut[]>(listed, (rows) =>
          rows?.filter((one) => one.key !== key),
        );
        dropTheHistory(queryClient);
      },
    },
  });

  return {
    catalogues: query.data,
    setEnabled: (key, enabled) => switched.mutate({ key, data: { enabled } }),
    remove: (key) => removed.mutate({ key }),
    isWorking: switched.isPending || removed.isPending,
    error: loadError(query.error) ?? switched.error ?? removed.error,
  };
}

/**
 * Every typed catalogue write records a history row through `roster_log` and
 * leaves the settings record alone, so the history is dropped here by name.
 * Without it the history panel on the same screen misses the change until a
 * reload.
 */
function dropTheHistory(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({
    queryKey: getGetCatalogueHistoryQueryKey(),
  });
}

/** The list's error, or null for none and for the 404 meaning not offered. */
function loadError(error: unknown): unknown {
  return error instanceof ApiError && error.status === 404 ? null : error;
}

export interface UseCatalogueAddingResult {
  /** `onDone` runs only once the server took it, so a refused form keeps what was typed. */
  add: (catalogue: AddedCatalogueIn, onDone: () => void) => void;
  isAdding: boolean;
  error: unknown;
}

/** Adding a typed catalogue: the server resolves its host before answering. */
export function useCatalogueAdding(): UseCatalogueAddingResult {
  const queryClient = useQueryClient();
  const added = useAddCatalogue({
    mutation: {
      // The newest is the last, since the list is oldest first.
      onSuccess: (row) => {
        queryClient.setQueryData<AddedCatalogueOut[]>(
          getListAddedCataloguesQueryKey(),
          (rows) => [...(rows ?? []), row],
        );
        dropTheHistory(queryClient);
      },
    },
  });
  return {
    add: (catalogue, onDone) =>
      added.mutate({ data: catalogue }, { onSuccess: onDone }),
    isAdding: added.isPending,
    error: added.error,
  };
}
