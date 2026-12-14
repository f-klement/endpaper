import { useState, type FormEvent } from "react";

import { type AccruedFeeOut, PaymentMethod } from "../../api/generated/model";
import { Button, ErrorState, Modal } from "../../components";
import { useTranslation, type MessageKey } from "../../i18n";
import { formatFee } from "../../lib/money";

/** One payment's send and how it went, as each page's payment hook answers it. */
export interface ChargedFeePayment {
  pay: (totalMinor: number, method: PaymentMethod, feeIds?: number[]) => void;
  isPaying: boolean;
  /** The refusal, worded by the caller where it words fee refusals. */
  error: unknown;
}

/** The methods offered, cash first, as the Pay dialog offers them (Q321). */
const METHODS: readonly { method: PaymentMethod; label: MessageKey }[] = [
  { method: PaymentMethod.cash, label: "patronFees.method.cash" },
  { method: PaymentMethod.card, label: "patronFees.method.card" },
  { method: PaymentMethod.transfer, label: "patronFees.method.transfer" },
  { method: PaymentMethod.other, label: "patronFees.method.other" },
];

/**
 * The fee a return just charged (Q136), on the record and on a phone holding
 * the patron (Q348): its amount, what is owed in all now, and either Collected
 * now, one payment of that amount to that fee alone, or Leave open, which
 * sends nothing and leaves the fee on the patron's ledger.
 *
 * **The caller makes the payment's key as this popup opens**: a wrapper
 * mounted with the popup calls its page's payment hook, so a double click is
 * one receipt and the next fee's popup gets its own key.
 */
export default function ChargedFee({
  fee,
  payment,
  onClose,
}: {
  fee: AccruedFeeOut;
  payment: ChargedFeePayment;
  onClose: () => void;
}) {
  const { t, locale } = useTranslation();
  const [method, setMethod] = useState<PaymentMethod>(PaymentMethod.cash);
  const money = (minor: number) => formatFee(minor, fee.currency, null, locale);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    payment.pay(fee.amount_minor, method, [fee.fee_id]);
  };

  return (
    <Modal title={t("recordDesk.fee.title")} onClose={onClose}>
      <form onSubmit={submit} className="space-y-3 text-sm">
        <p>
          {t("recordDesk.fee.charged", {
            amount: money(fee.amount_minor),
            owed: money(fee.owed_minor),
          })}
        </p>
        <label className="block">
          <span className="block mb-1">{t("patronFees.paidBy")}</span>
          <select
            className="w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
            value={method}
            onChange={(event) => setMethod(event.target.value as PaymentMethod)}
          >
            {METHODS.map((option) => (
              <option key={option.method} value={option.method}>
                {t(option.label)}
              </option>
            ))}
          </select>
        </label>
        {payment.error != null && (
          <ErrorState
            error={payment.error}
            fallback={t("patronFees.couldNotPay")}
          />
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t("recordDesk.fee.leaveOpen")}
          </Button>
          <Button type="submit" disabled={payment.isPaying}>
            {payment.isPaying
              ? t("patronFees.paying")
              : t("recordDesk.fee.collected")}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
