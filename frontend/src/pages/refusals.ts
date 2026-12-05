/**
 * A server refusal in the reader's language, by the `code` beside its
 * message.
 *
 * The server's sentence is English and would otherwise reach a German reader
 * as it stands. Each page passes the refusals it words itself, since one code
 * can need a different sentence on two pages: a lent copy refused the trash
 * on the book page and refused a merge on the duplicates page.
 */

import { ApiError } from "../api/mutator";
import type { MessageKey, Translate } from "../i18n";

/**
 * The `code` of the 409 refusing to withdraw, trash or merge away a copy that
 * is out; `COPY_ON_LOAN` in `backend/routers/books.py`.
 */
export const COPY_ON_LOAN = "copy_on_loan";

/**
 * The refusal in `refusals` the error's `code` names, as an `Error` carrying
 * the reader's sentence; any other error as it came.
 *
 * **Own keys only**, so a code that happens to name an `Object.prototype`
 * member, such as `constructor`, finds nothing rather than a function.
 */
export function inReadersWords(
  error: unknown,
  t: Translate,
  refusals: Readonly<Record<string, MessageKey>>,
): unknown {
  const code = error instanceof ApiError ? error.code : undefined;
  const key =
    code !== undefined && Object.hasOwn(refusals, code)
      ? refusals[code]
      : undefined;
  return key ? new Error(t(key)) : error;
}
