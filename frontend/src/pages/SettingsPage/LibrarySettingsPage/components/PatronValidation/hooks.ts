import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  getGetPatronValidationQueryKey,
  useAddValidationCaller,
  useGetPatronValidation,
  useRemoveValidationCaller,
  useSetPatronValidation,
} from "../../../../../api/generated/endpoints/patron-validation/patron-validation";
import type {
  PatronValidationOut,
  ValidationCallerAddedOut,
} from "../../../../../api/generated/model";

export interface UsePatronValidationResult {
  /** The two switches and the callers; undefined while loading. */
  validation: PatronValidationOut | undefined;
  /** The caller just added, with its secret, until it is put away. */
  added: ValidationCallerAddedOut | undefined;
  setEnabled: (enabled: boolean) => void;
  setSip2Enabled: (enabled: boolean) => void;
  addCaller: (name: string, onDone: () => void) => void;
  removeCaller: (callerId: number) => void;
  /** Put the secret away: out of this hook's state and the mutation cache. */
  dismiss: () => void;
  isSaving: boolean;
  /** A list that would not load. */
  error: unknown;
  /** A refused write: the 409 on an add carries its `code`. */
  saveError: unknown;
}

/**
 * The patron validation door's switch, SIP2's, and the callers both serve,
 * for an admin in library mode, which is where the section is drawn.
 *
 * **The secret is held in two places while it is shown, and in neither after.**
 * The server keeps only its digest and answers it on the add alone. It sits
 * in this hook's state and in the add's mutation cache entry; Done, or
 * withdrawing its caller, clears both, and the entry also goes as the section
 * unmounts. An add drops the list's key and lets the read refill it without
 * the secret, rather than writing the added row into the query cache, where
 * it would outlive the section for as long as the tab stays open.
 *
 * **Each switch sends its own alone.** The write leaves a switch it is not
 * sent as stored, so the other, which another admin may have changed since
 * this screen read it, is never written back from a stale read.
 */
export function usePatronValidation(): UsePatronValidationResult {
  const queryClient = useQueryClient();
  const key = getGetPatronValidationQueryKey();
  const query = useGetPatronValidation();
  const [added, setAdded] = useState<ValidationCallerAddedOut>();
  const reread = () => void queryClient.invalidateQueries({ queryKey: key });

  const set = useSetPatronValidation({
    mutation: { onSuccess: (answer) => queryClient.setQueryData(key, answer) },
  });
  const add = useAddValidationCaller({
    mutation: {
      // The mutation cache holds the answer, secret and all, for its gcTime
      // after the section unmounts; nought drops it as the section goes.
      gcTime: 0,
      onSuccess: (caller) => {
        setAdded(caller);
        reread();
      },
    },
  });
  // Without the reset the answer stays in `add.data` and the mutation cache,
  // where devtools read it, until the section unmounts.
  const putAway = () => {
    setAdded(undefined);
    add.reset();
  };
  const remove = useRemoveValidationCaller({
    mutation: {
      onSuccess: (_, { callerId }) => {
        // A secret on screen for a caller just withdrawn opens nothing.
        if (added?.id === callerId) putAway();
        reread();
      },
    },
  });

  return {
    validation: query.data,
    added,
    setEnabled: (enabled) => set.mutate({ data: { enabled } }),
    setSip2Enabled: (enabled) =>
      set.mutate({ data: { sip2_enabled: enabled } }),
    addCaller: (name, onDone) =>
      add.mutate({ data: { name } }, { onSuccess: () => onDone() }),
    removeCaller: (callerId) => remove.mutate({ callerId }),
    dismiss: putAway,
    isSaving: set.isPending || add.isPending || remove.isPending,
    error: query.error,
    saveError: set.error ?? add.error ?? remove.error,
  };
}
