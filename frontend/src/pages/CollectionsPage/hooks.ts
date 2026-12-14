/**
 * Data for the collections page.
 *
 * Every mutation invalidates the collections list and, where it can change
 * what a book payload says, the book caches too: a rename changes the
 * `collection_name` on every book filed there, a prefix its
 * `call_number_prefix`, and a delete unfiles them.
 */

import { useQueryClient } from "@tanstack/react-query";

import { useSortedByName } from "../../i18n";

import {
  getListCollectionsQueryKey,
  useCreateCollection,
  useDeleteCollection,
  useListCollections,
  useRenameCollection,
  useSetCollectionAccess,
  useSetCollectionMoves,
  useSetCollectionPrefix,
} from "../../api/generated/endpoints/collections/collections";
import { getGetStatsQueryKey } from "../../api/generated/endpoints/stats/stats";
import type {
  CollectionAccess,
  CollectionOut,
} from "../../api/generated/model";
import { useInvalidate } from "../../api/invalidate";

export interface UseCollectionsResult {
  collections: CollectionOut[];
  isLoading: boolean;
  error: unknown;
  refetch: () => void;

  create: (name: string) => void;
  isCreating: boolean;
  createError: unknown;

  rename: (collection: CollectionOut, name: string) => void;
  isRenaming: boolean;
  renameError: unknown;

  remove: (collection: CollectionOut) => void;
  isRemoving: boolean;
  removeError: unknown;

  setAccess: (collection: CollectionOut, access: CollectionAccess) => void;
  isSettingAccess: boolean;
  setAccessError: unknown;

  /** Name where its copies move after `days`, or stop with `null`. */
  setMoves: (
    collection: CollectionOut,
    move: { days: number; destinationId: number } | null,
  ) => void;
  isSettingMoves: boolean;
  setMovesError: unknown;

  setPrefix: (collection: CollectionOut, prefix: string | null) => void;
  isSettingPrefix: boolean;
  setPrefixError: unknown;
}

export function useCollections(): UseCollectionsResult {
  const queryClient = useQueryClient();
  const invalidate = useInvalidate();
  const query = useListCollections({ query: { retry: false } });
  // The endpoint orders by `lower(name)`, which is a case fold and not a
  // collation: it still files every accented name after `z`. See
  // `lib/nameOrder.ts`.
  const collections = useSortedByName(query.data);

  const refreshList = () =>
    void queryClient.invalidateQueries({
      queryKey: getListCollectionsQueryKey(),
    });

  // A rename shows up inside every book payload as `collection_name`, and a
  // delete unfiles books outright, so both drop the book caches as well as the
  // list. Creating one cannot change any book, so it does not.
  const refreshEverything = () => {
    refreshList();
    // `invalidate.listings()` rather than `["/api/books"]`: the grid is an
    // infinite query and a hand-written key does not match it.
    invalidate.listings();
    void queryClient.invalidateQueries({ queryKey: getGetStatsQueryKey() });
  };

  const create = useCreateCollection({ mutation: { onSuccess: refreshList } });
  const rename = useRenameCollection({
    mutation: { onSuccess: refreshEverything },
  });
  // The mark changes no book payload: a book page reads it off this list.
  const setAccess = useSetCollectionAccess({
    mutation: { onSuccess: refreshList },
  });
  // A move rule changes no book payload until the ticker moves a copy.
  const setMoves = useSetCollectionMoves({
    mutation: { onSuccess: refreshList },
  });
  // A prefix shows inside every book payload filed there, as
  // `call_number_prefix`, so it drops the book caches as a rename does.
  const setPrefix = useSetCollectionPrefix({
    mutation: { onSuccess: refreshEverything },
  });
  const remove = useDeleteCollection({
    mutation: { onSuccess: refreshEverything },
  });

  return {
    collections,
    isLoading: query.isPending,
    error: query.error,
    refetch: () => void query.refetch(),

    create: (name) => create.mutate({ data: { name } }),
    isCreating: create.isPending,
    createError: create.error,

    rename: (collection, name) =>
      rename.mutate({ collectionId: collection.id, data: { name } }),
    isRenaming: rename.isPending,
    renameError: rename.error,

    remove: (collection) => remove.mutate({ collectionId: collection.id }),
    isRemoving: remove.isPending,
    removeError: remove.error,

    setAccess: (collection, access) =>
      setAccess.mutate({ collectionId: collection.id, data: { access } }),
    isSettingAccess: setAccess.isPending,
    setAccessError: setAccess.error,

    setMoves: (collection, move) =>
      setMoves.mutate({
        collectionId: collection.id,
        data: {
          moves_after_days: move?.days ?? null,
          moves_to_collection_id: move?.destinationId ?? null,
        },
      }),
    isSettingMoves: setMoves.isPending,
    setMovesError: setMoves.error,

    setPrefix: (collection, prefix) =>
      setPrefix.mutate({
        collectionId: collection.id,
        data: { call_number_prefix: prefix },
      }),
    isSettingPrefix: setPrefix.isPending,
    setPrefixError: setPrefix.error,
  };
}
