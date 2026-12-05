/**
 * Data for the reset page: asking for a code, and spending one on a new
 * password (ticket 826, phase 3).
 *
 * **Nothing here signs anybody in**, and nothing is stored: the code and the
 * password live in the form's state and in the one request that spends them,
 * and leave the mutation cache the moment it settles.
 */

import { useState } from "react";

import {
  usePatronReset,
  usePatronResetRequest,
} from "../../api/generated/endpoints/patron/patron";
import type { PatronReset } from "../../api/generated/model";
import { ApiError } from "../../api/mutator";

/**
 * Why asking for a code was refused. **A name never is**: the server answers
 * every name alike, so the only refusals are the address's ceiling and
 * patron accounts being off, neither of which says anything of the name.
 */
export type RequestRefusal = "tooMany" | "notOffered" | "other";

/** Why a new password was refused, as the page words it; `other` keeps the server's sentence. */
export type ResetRefusal =
  | "badCode"
  | "tooMany"
  | "notOffered"
  | "tooCommon"
  | "isUsername"
  | "isCardNumber"
  | "other";

const REQUEST_REFUSAL_BY_STATUS: Record<number, RequestRefusal> = {
  429: "tooMany",
  404: "notOffered",
};

export function requestRefusalOf(error: unknown): RequestRefusal | null {
  if (error == null) return null;
  if (!(error instanceof ApiError)) return "other";
  return REQUEST_REFUSAL_BY_STATUS[error.status] ?? "other";
}

const RESET_REFUSAL_BY_STATUS: Record<number, ResetRefusal> = {
  403: "badCode",
  429: "tooMany",
  404: "notOffered",
};

/** The `code` beside a 400, which the server sends only past a live code. */
const PASSWORD_REFUSALS: Record<string, ResetRefusal> = {
  too_common: "tooCommon",
  is_username: "isUsername",
  is_card_number: "isCardNumber",
};

/**
 * Which refusal an error is. A 403 is every code that sets nothing, used,
 * expired or never issued alike, because the server will not say which.
 */
export function resetRefusalOf(error: unknown): ResetRefusal | null {
  if (error == null) return null;
  if (!(error instanceof ApiError)) return "other";
  return (
    RESET_REFUSAL_BY_STATUS[error.status] ??
    PASSWORD_REFUSALS[error.code ?? ""] ??
    "other"
  );
}

export interface UseResetRequestResult {
  ask: (name: string) => void;
  isAsking: boolean;
  /** Whether the server has answered. It answers the same whatever matched. */
  answered: boolean;
  refusal: RequestRefusal | null;
  error: unknown;
}

/**
 * Ask for a reset code by username or email address. The answer carries
 * nothing, so all this keeps of it is that it came.
 */
export function useResetRequest(): UseResetRequestResult {
  const [answered, setAnswered] = useState(false);
  const mutation = usePatronResetRequest({
    mutation: {
      // The name typed is a guess at somebody's account, so it is not kept
      // in the mutation cache beyond this page.
      gcTime: 0,
      onSuccess: () => {
        setAnswered(true);
        mutation.reset();
      },
    },
  });
  return {
    // `mutate`, not `mutateAsync`: the refusal is read from `error`.
    ask: (name) => {
      setAnswered(false);
      mutation.mutate({ data: { name } });
    },
    isAsking: mutation.isPending,
    answered,
    refusal: requestRefusalOf(mutation.error),
    error: mutation.error,
  };
}

export interface UseNewPasswordResult {
  /** `onRefused` runs on any failure: the form clears both password fields there. */
  setPassword: (body: PatronReset, onRefused: () => void) => void;
  isSetting: boolean;
  /** Whether the password is set. It signs nobody in. */
  done: boolean;
  refusal: ResetRefusal | null;
  error: unknown;
}

/** Spend a reset code on a new password. */
export function useNewPassword(): UseNewPasswordResult {
  const [done, setDone] = useState(false);
  const mutation = usePatronReset({
    mutation: {
      // `gcTime: 0` with the reset: the call's variables are the code and the
      // password, and a reset alone leaves the call in the mutation cache for
      // five minutes (`PatronPage/hooks.ts` does the same for sign in).
      gcTime: 0,
      onSuccess: () => {
        setDone(true);
        mutation.reset();
      },
    },
  });
  return {
    setPassword: (body, onRefused) =>
      mutation.mutate({ data: body }, { onError: onRefused }),
    isSetting: mutation.isPending,
    done,
    refusal: resetRefusalOf(mutation.error),
    error: mutation.error,
  };
}
