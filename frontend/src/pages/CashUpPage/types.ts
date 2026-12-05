import { PaymentMethod, Till } from "../../api/generated/model";
import type { MessageKey } from "../../i18n";

/** Each method by the name the payment form gives it. */
export const METHOD_NAMES: Record<PaymentMethod, MessageKey> = {
  [PaymentMethod.cash]: "patronFees.method.cash",
  [PaymentMethod.card]: "patronFees.method.card",
  [PaymentMethod.transfer]: "patronFees.method.transfer",
  [PaymentMethod.other]: "patronFees.method.other",
};

export const TILL_NAMES: Record<Till, MessageKey> = {
  [Till.desk]: "cashUp.till.desk",
  [Till.station]: "cashUp.till.station",
};

/** A sum in minor units, written in the cash up's currency. */
export type Money = (minor: number) => string;
