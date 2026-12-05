/**
 * Data for the first run: whether it is due, the admin record it starts from,
 * and its one write.
 *
 * **No write path of its own.** Done sends one `PUT /api/settings`, the route
 * every settings screen saves through, so the server's rules for each switch
 * hold here as they hold there.
 */

import { useQueryClient } from "@tanstack/react-query";

import {
  getGetFeatureFlagsQueryKey,
  getGetSettingsQueryKey,
  useGetSettings,
  useUpdateSettings,
} from "../../api/generated/endpoints/settings/settings";
import type { SettingsOut, SettingsUpdate } from "../../api/generated/model";

/**
 * True while an admin is signed in and nobody has chosen household or
 * library. **Asked only for an admin**: the record answers a member 403, and
 * the first run is the first admin's to take.
 */
export function useSetupPending(isAdmin: boolean): boolean {
  const query = useGetSettings({ query: { enabled: isAdmin, retry: false } });
  return isAdmin && query.data?.setup_pending === true;
}

export interface UseFirstRunResult {
  /** Undefined until it loads. */
  settings: SettingsOut | undefined;
  isLoading: boolean;
  error: unknown;
  /** Writes `update`, then calls `onSaved` once the server has stored it. */
  save: (update: SettingsUpdate, onSaved: () => void) => void;
  isSaving: boolean;
  saveError: unknown;
}

export function useFirstRun(): UseFirstRunResult {
  const queryClient = useQueryClient();
  const query = useGetSettings({ query: { retry: false } });
  const mutation = useUpdateSettings({
    mutation: {
      onSuccess: (updated: SettingsOut) => {
        // The record now says `setup_pending: false`, which is what takes the
        // shell's gate down; the flags carry `library_mode` to every member.
        queryClient.setQueryData(getGetSettingsQueryKey(), updated);
        void queryClient.invalidateQueries({
          queryKey: getGetFeatureFlagsQueryKey(),
        });
      },
    },
  });

  return {
    settings: query.data,
    isLoading: query.isLoading,
    error: query.error,
    // `mutate`, not `mutateAsync`: the failure is read from `saveError`.
    save: (update, onSaved) =>
      mutation.mutate({ data: update }, { onSuccess: onSaved }),
    isSaving: mutation.isPending,
    saveError: mutation.error,
  };
}
