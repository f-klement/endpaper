/**
 * Data access for the library news editor (ticket 884).
 *
 * Every write drops the admin's list, and marks the two readers' copies stale
 * for whatever draws the public catalogue or a Lectern in this browser.
 */

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  getListNewsQueryKey,
  useCreateNews,
  useDeleteNews,
  useListNews,
  useUpdateNews,
} from "../../../api/generated/endpoints/news/news";
import { getListPublicNewsQueryKey } from "../../../api/generated/endpoints/public/public";
import { getListVisitNewsQueryKey } from "../../../api/generated/endpoints/visit/visit";
import type { NewsItemIn, NewsItemOut } from "../../../api/generated/model";

export interface UseNewsResult {
  /** Every item, newest first; `undefined` until they load. */
  items: NewsItemOut[] | undefined;
  loadError: unknown;
  /** The latest write's refusal, or null once a later write starts. */
  writeError: unknown;
  isWriting: boolean;
  /** A new item, or `id`'s edited whole; `onDone` once it is stored. */
  save: (id: number | null, item: NewsItemIn, onDone: () => void) => void;
  remove: (id: number) => void;
}

/**
 * The news as an admin edits it. `enabled` is false in a household, where the
 * routes answer 404.
 */
export function useNews(enabled: boolean): UseNewsResult {
  const queryClient = useQueryClient();
  const list = useListNews({ query: { enabled } });
  const stored = {
    mutation: {
      onSuccess: () => {
        for (const queryKey of [
          getListNewsQueryKey(),
          getListPublicNewsQueryKey(),
          getListVisitNewsQueryKey(),
        ]) {
          void queryClient.invalidateQueries({ queryKey });
        }
      },
    },
  };
  const creating = useCreateNews(stored);
  const updating = useUpdateNews(stored);
  const removing = useDeleteNews(stored);
  const writes = { creating, updating, removing };
  // Only the latest write's error, for the reason `useWelcome` gives.
  const [latest, setLatest] = useState<keyof typeof writes | null>(null);

  return {
    items: list.data,
    loadError: list.error,
    writeError: latest === null ? null : (writes[latest].error ?? null),
    isWriting: Object.values(writes).some((write) => write.isPending),
    save: (id, data, onDone) => {
      if (id === null) {
        setLatest("creating");
        creating.mutate({ data }, { onSuccess: onDone });
        return;
      }
      setLatest("updating");
      updating.mutate({ newsId: id, data }, { onSuccess: onDone });
    },
    remove: (id) => {
      setLatest("removing");
      removing.mutate({ newsId: id });
    },
  };
}
