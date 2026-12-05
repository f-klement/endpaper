/**
 * Data for the join page: the one write, and what its refusal means.
 *
 * **Nothing here signs anybody in**, and nothing is stored: the code lives in
 * the form's state and in the request that spends it. Signing in is phase 2
 * of ticket 826.
 */

import { useJoin } from "../../api/generated/endpoints/patron/patron";
import type { PatronJoin } from "../../api/generated/model";
import { ApiError } from "../../api/mutator";

/** Why a join was refused, as the page words it; `other` keeps the server's sentence. */
export type JoinRefusal =
  | "badCode"
  | "notOffered"
  | "taken"
  | "tooCommon"
  | "isUsername"
  | "isCardNumber"
  | "other";

/** The `code` beside a 400 or 409 refusal, as the page's own word for it. */
const REFUSAL_CODES: Record<string, JoinRefusal> = {
  taken: "taken",
  too_common: "tooCommon",
  is_username: "isUsername",
  is_card_number: "isCardNumber",
};

/**
 * Which refusal an error is. A 403 is every code that opens nothing, whatever
 * the reason, because the server will not say which; a 404 is patron accounts
 * being off here.
 */
export function refusalOf(error: unknown): JoinRefusal | null {
  if (error == null) return null;
  if (!(error instanceof ApiError)) return "other";
  if (error.status === 403) return "badCode";
  if (error.status === 404) return "notOffered";
  return REFUSAL_CODES[error.code ?? ""] ?? "other";
}

export interface UsePatronJoinResult {
  join: (body: PatronJoin) => void;
  isJoining: boolean;
  /** The username of the account just opened, or null. */
  joined: string | null;
  refusal: JoinRefusal | null;
  error: unknown;
}

export function usePatronJoin(): UsePatronJoinResult {
  const mutation = useJoin();
  return {
    // `mutate`, not `mutateAsync`: the refusal is read from `error`.
    join: (body) => mutation.mutate({ data: body }),
    isJoining: mutation.isPending,
    joined: mutation.data?.username ?? null,
    refusal: refusalOf(mutation.error),
    error: mutation.error,
  };
}
