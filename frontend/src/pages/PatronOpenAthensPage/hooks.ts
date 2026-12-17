/**
 * Data access for the OpenAthens sign in page: asking the server for an
 * OpenAthens session for the signed in patron, once, and following it.
 */

import { useEffect, useRef } from "react";

import { useStartOpenathensSession } from "../../api/generated/endpoints/openathens/openathens";
import { ApiError } from "../../api/mutator";

/** Why the server would not send the patron on, as the page words it. */
export type HandoffRefusal = "expired" | "notOffered" | "notSent";

export interface UseOpenAthensHandoffResult {
  isSending: boolean;
  refusal: HandoffRefusal | null;
}

/** A 403 is an expired card and a 404 a library with no OpenAthens; anything else did not go. */
function refusalOf(error: unknown): HandoffRefusal | null {
  if (error == null) return null;
  if (error instanceof ApiError && error.status === 403) return "expired";
  if (error instanceof ApiError && error.status === 404) return "notOffered";
  return "notSent";
}

/**
 * Once a patron is signed in and OpenAthens' `returnData` is in hand, ask for
 * a session and send the browser where the server answers.
 *
 * **Asked once per sign in**: a 401 clears the patron's token
 * (`api/mutator.ts`), which shows the form again, and the next sign in asks
 * again. `go` replaces the location, so Back does not land here to send the
 * patron on a second time; a test hands its own.
 */
export function useOpenAthensHandoff(
  returnData: string | null,
  signedIn: boolean,
  go: (address: string) => void = (address) => window.location.replace(address),
): UseOpenAthensHandoffResult {
  const asked = useRef(false);
  const starting = useStartOpenathensSession({
    mutation: { onSuccess: (out) => go(out.session_initiator_url) },
  });
  const { mutate } = starting;

  useEffect(() => {
    if (!signedIn) {
      asked.current = false;
      return;
    }
    if (returnData === null || asked.current) return;
    asked.current = true;
    mutate({ data: { return_data: returnData } });
  }, [signedIn, returnData, mutate]);

  return {
    isSending: starting.isPending || starting.isSuccess,
    refusal: refusalOf(starting.error),
  };
}
