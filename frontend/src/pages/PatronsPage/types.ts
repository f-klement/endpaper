/**
 * The words a fee, a payment method and a refusal are spoken in, shared by the
 * Fees box and the receipt it prints.
 */

import { FeeKind, PaymentMethod, type FeeOut } from "../../api/generated/model";
import { ApiError } from "../../api/mutator";
import type { MessageKey, Translate } from "../../i18n";

/**
 * What a fee is for, in a line.
 *
 * **A title the reader may not see is named as not shown**, as the server
 * marks it (`withheld`), and never left blank: a blank reads as a fee for
 * nothing. The desk and the receipt word it apart (`withheld`), since on the
 * receipt the reader is the patron. A late fee whose loan has gone,
 * anonymised, says only that it was a late return. A hand charge reads by its
 * reason, which a station is not sent.
 *
 * **Every kind is named here, and a new one fails typecheck at the `never`**:
 * without it a kind the server adds would read as a hand charge, on the desk
 * and on the patron's receipt alike.
 */
export function feeTitle(
  fee: FeeOut,
  t: Translate,
  withheld: MessageKey = "patronFees.withheldTitle",
): string {
  switch (fee.kind) {
    case FeeKind.manual:
      return manualTitle(fee, t);
    case FeeKind.overdue:
      return loanTitle(fee, t, withheld, OVERDUE);
    case FeeKind.card_fee:
      return t("patronFees.cardFee");
    case FeeKind.replacement:
      return loanTitle(fee, t, withheld, REPLACEMENT);
    case FeeKind.processing:
      return loanTitle(fee, t, withheld, PROCESSING);
    default: {
      const unnamed: never = fee.kind;
      return unnamed;
    }
  }
}

/** A hand charge's title, by its reason where this reader is sent it. */
function manualTitle(fee: FeeOut, t: Translate): string {
  return fee.reason != null
    ? t("patronFees.handCharge", { reason: fee.reason })
    : t("patronFees.manual");
}

/** The words of a fee charged on a loan: with its title, and where the loan has gone. */
export interface LoanWords {
  titled: MessageKey;
  untitled: MessageKey;
}

export const OVERDUE: LoanWords = {
  titled: "patronFees.overdue",
  untitled: "patronFees.overdueUntitled",
};
export const REPLACEMENT: LoanWords = {
  titled: "patronFees.replacementOf",
  untitled: "patronFees.replacement",
};
export const PROCESSING: LoanWords = {
  titled: "patronFees.processingOf",
  untitled: "patronFees.processing",
};

/**
 * A fee charged on a loan, by its loan's title where this reader may see it,
 * so two lost copies on one patron read as two lines.
 */
function loanTitle(
  fee: FeeOut,
  t: Translate,
  withheld: MessageKey,
  words: LoanWords,
): string {
  const loan = fee.loan;
  if (loan == null) return t(words.untitled);
  const title = loan.withheld ? t(withheld) : (loan.title ?? t(withheld));
  return t(words.titled, { title });
}

const METHODS: Record<PaymentMethod, MessageKey> = {
  [PaymentMethod.cash]: "patronFees.method.cash",
  [PaymentMethod.card]: "patronFees.method.card",
  [PaymentMethod.transfer]: "patronFees.method.transfer",
  [PaymentMethod.other]: "patronFees.method.other",
};

/** The catalogue key naming a payment method. */
export function methodKey(method: PaymentMethod): MessageKey {
  return METHODS[method];
}

/** Every method, in the order the payment form offers them. */
export const PAYMENT_METHODS = Object.keys(METHODS) as PaymentMethod[];

const REFUSALS: Record<string, MessageKey> = {
  overpaid: "patronFees.refused.overpaid",
  overwaived: "patronFees.refused.overwaived",
  fee_settled: "patronFees.refused.feeSettled",
  fees_not_in_force: "patronFees.refused.feesNotInForce",
  receipt_voided: "patronFees.refused.receiptVoided",
  receipt_anonymised: "patronFees.refused.anonymised",
  fee_anonymised: "patronFees.refused.anonymised",
  mixed_currencies: "patronFees.refused.mixedCurrencies",
  fee_not_owed: "patronFees.refused.feeNotOwed",
  request_key_taken: "patronFees.refused.requestKeyTaken",
  fee_not_refundable: "patronFees.refused.notRefundable",
  refund_voided: "patronFees.refused.refundVoided",
  refund_anonymised: "patronFees.refused.anonymised",
  refunded: "patronFees.refused.refunded",
};

/**
 * A fee write's refusal in the reader's language where its `code` is one the
 * desk knows, or the error as thrown for `ErrorState` to word.
 */
export function wordedRefusal(error: unknown, t: Translate): unknown {
  if (!(error instanceof ApiError) || error.code === undefined) return error;
  const key = REFUSALS[error.code];
  return key === undefined ? error : t(key);
}

/**
 * A refund's refusal in the reader's language, as `wordedRefusal` words any
 * fee write's, and a 422 as more than is due back.
 *
 * **Worded by its status**: the server answers `over_refund` as a validation
 * entry on the amount (`routers/fees.py::_over_refund`), a list the mutator
 * reads no `code` from, and the dialog sends nothing else a 422 could refuse.
 * It is reached when another desk gave part of the due after this dialog
 * opened, so the dialog's own check passed against the older figure.
 */
export function refundRefusal(error: unknown, t: Translate): unknown {
  if (error instanceof ApiError && error.status === 422)
    return t("patronFees.refused.overRefund");
  return wordedRefusal(error, t);
}
