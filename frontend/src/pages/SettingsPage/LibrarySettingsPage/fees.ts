/**
 * The overdue rule grid as data: which rule a cell holds, and which one it
 * falls through to when it holds none.
 *
 * **The server's `fees.terms_for` is the rule; this draws it.** Who the patron
 * is outranks what they borrowed: a cell for a category and a collection with
 * no rule of its own takes the category's rule, then the collection's, then
 * the default. The no fees mark is a patron's and has no cell, so it is not
 * here. Drawing the fall through wrongly would show an
 * admin a charge the desk never makes, which is why the order has a test of
 * every arm (`tests/pages/SettingsPage/LibrarySettingsPage/fees.test.ts`).
 *
 * Beside it, what the screen's forms send: a cell's terms read from its boxes
 * at the currency's decimals, and a refusal worded by its code.
 */

import {
  FeePer,
  type FeeRuleOut,
  type FeeTermsIn,
  type Locale,
} from "../../../api/generated/model";
import { ApiError } from "../../../api/mutator";
import type { Translate } from "../../../i18n";
import type { MessageKey } from "../../../i18n/en";
import { feeForInput, parseFee } from "../../../lib/money";

/** One rule's key: `null` on a side is "every patron" or "every collection". */
export interface RuleKey {
  category: number | null;
  collection: number | null;
}

/** The word the rule routes take for the null side of a key. */
const DEFAULT_SIDE = "default";

/** One side of a key as the rule routes spell it in their path. */
export function pathSide(side: number | null): string {
  return side === null ? DEFAULT_SIDE : String(side);
}

/** Whether two keys name the same cell. */
export function sameKey(a: RuleKey, b: RuleKey): boolean {
  return a.category === b.category && a.collection === b.collection;
}

/** The rule in force for exactly this key, or `undefined` for none. */
export function currentRule(
  rules: FeeRuleOut[],
  key: RuleKey,
): FeeRuleOut | undefined {
  return rules.find(
    (rule) =>
      rule.superseded_at == null &&
      sameKey(
        { category: rule.category_id, collection: rule.collection_id },
        key,
      ),
  );
}

/**
 * The keys a cell with no rule of its own asks next, in order: the
 * category's, then the collection's, then the default. A cell with one side
 * already null has only the default left, and the default cell has nothing.
 */
function fallbacks(key: RuleKey): RuleKey[] {
  const { category, collection } = key;
  if (category === null && collection === null) return [];
  if (category === null || collection === null) {
    return [{ category: null, collection: null }];
  }
  return [
    { category, collection: null },
    { category: null, collection },
    { category: null, collection: null },
  ];
}

/**
 * The key whose rule a cell with no rule of its own is charged under, or
 * `null` where the lookup finds none and nothing is charged.
 */
export function fallsThroughTo(
  rules: FeeRuleOut[],
  key: RuleKey,
): RuleKey | null {
  return (
    fallbacks(key).find((each) => currentRule(rules, each) !== undefined) ??
    null
  );
}

/** A charging rule's terms as the cell's form holds them: boxes are strings. */
export interface TermsDraft {
  amount: string;
  per: FeePer;
  grace: string;
  cap: string;
  skipClosedDays: boolean;
}

/** A blank form, for a cell with no rule of its own yet. */
export const BLANK_TERMS: TermsDraft = {
  amount: "",
  per: FeePer.day,
  grace: "0",
  cap: "",
  skipClosedDays: false,
};

/** The form opened on a rule in force; a free one opens blank. */
export function termsDraftOf(
  rule: FeeRuleOut | undefined,
  exponent: number,
  locale: Locale,
): TermsDraft {
  if (rule === undefined || rule.amount_minor === null) return BLANK_TERMS;
  return {
    amount: feeForInput(rule.amount_minor, exponent, locale),
    per: rule.per ?? FeePer.day,
    grace: String(rule.grace_days ?? 0),
    cap: feeForInput(rule.cap_minor, exponent, locale),
    skipClosedDays: rule.skip_closed_days ?? false,
  };
}

/**
 * The most grace days a rule may carry, `FEE_GRACE_DAYS_MAX` in
 * backend/models.py. Refused here so a 31 is named as the grace box rather
 * than coming back as the generic rule refusal.
 */
const GRACE_DAYS_MAX = 30;

/** Which box could not be read, so the form names it. */
export type TermsProblem = "amount" | "grace" | "cap";

/**
 * The body a charging rule is sent as, or the box that cannot be read.
 *
 * An amount is required, since an empty one would be a free rule, which is
 * its own button: the two gestures mean different things to a patron. The
 * server bounds every figure and says so with a 422; this refuses only what
 * it could not send at all, a typo or too many decimals, and grace days
 * past the bound its own sentence states.
 */
export function termsBody(
  draft: TermsDraft,
  exponent: number,
  locale: Locale,
): FeeTermsIn | TermsProblem {
  const amount = parseFee(draft.amount, exponent, locale);
  if (amount == null) return "amount";
  const grace = draft.grace.trim() === "" ? "0" : draft.grace.trim();
  if (!/^\d{1,2}$/.test(grace) || Number(grace) > GRACE_DAYS_MAX) {
    return "grace";
  }
  const cap = parseFee(draft.cap, exponent, locale);
  if (cap === undefined) return "cap";
  return {
    amount_minor: amount,
    per: draft.per,
    grace_days: Number(grace),
    cap_minor: cap,
    skip_closed_days: draft.skipClosedDays,
  };
}

/** The body of a free rule: an amount of nothing, and nothing else. */
export const FREE_TERMS: FeeTermsIn = { amount_minor: null };

/** The `detail.code` of each refusal the fees screen words, from routers/fees.py. */
const REFUSALS: Partial<Record<string, MessageKey>> = {
  category_for_members: "fees.categories.forMembers",
  category_name_taken: "fees.categories.nameTaken",
  category_retired: "fees.categories.retired",
  currency_in_use: "fees.refused.currencyInUse",
};

/**
 * A refusal in the reader's language: one the fees screen knows by its code, a
 * 422 as `unprocessable`, since its `detail` is the server's English list,
 * and anything else as it came.
 */
export function feeRefusal(
  error: unknown,
  t: Translate,
  unprocessable: MessageKey,
): unknown {
  if (!(error instanceof ApiError)) return error;
  const known = error.code === undefined ? undefined : REFUSALS[error.code];
  if (known !== undefined) return new Error(t(known));
  if (error.status === 422) return new Error(t(unprocessable));
  return error;
}
