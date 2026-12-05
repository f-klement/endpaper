import { ApiError } from "../../../../../api/mutator";
import type { Translate } from "../../../../../i18n";
import type { MessageKey } from "../../../../../i18n/en";

/**
 * The sentence for each `code` a refused add or switch carries, by
 * `added.Refusal` in the backend.
 *
 * **A Map, not an object literal**, so a code the server sends that happens to
 * name an `Object.prototype` member, such as `constructor`, finds nothing.
 */
const REFUSALS: ReadonlyMap<string, MessageKey> = new Map([
  ["unparseable", "catalogues.added.refused.unparseable"],
  ["scheme", "catalogues.added.refused.scheme"],
  ["credentials", "catalogues.added.refused.credentials"],
  ["query", "catalogues.added.refused.query"],
  ["port", "catalogues.added.refused.port"],
  ["z3950_unmeasured", "catalogues.added.refused.z3950_unmeasured"],
  ["not_public", "catalogues.added.refused.not_public"],
  ["unresolvable", "catalogues.added.refused.unresolvable"],
  ["row", "catalogues.added.refused.row"],
]);

/** The statuses that refuse what was sent, rather than fail to answer. */
const REFUSED = new Set([400, 422]);

/**
 * A refused add or switch in the reader's language; any other error as it came.
 *
 * **No refusal quotes the server's own text.** A `row` sentence comes from
 * `targets` and names an internal key, and a 422 carries pydantic's English, so
 * a refusal with no code this maps is worded generically instead.
 */
export function inReadersWords(error: unknown, t: Translate): unknown {
  if (!(error instanceof ApiError) || !REFUSED.has(error.status)) return error;
  const key = REFUSALS.get(error.code ?? "");
  return new Error(t(key ?? "catalogues.added.refused.other"));
}
