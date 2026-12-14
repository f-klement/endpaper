import { useState, type FormEvent } from "react";

import {
  PaymentMethod,
  type Locale,
  type PayForAnotherOut,
  type ReceiptForAnotherOut,
} from "../../../api/generated/model";
import { Button, ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import {
  feeExponent,
  feeForInput,
  formatFee,
  parseFee,
} from "../../../lib/money";
import { usePayForAnother } from "../hooks";
import { methodKey, PAYMENT_METHODS, wordedRefusal } from "../types";

interface PayForAnotherProps {
  patronId: number;
  /** Back to the record this view stands in for. */
  onBack: () => void;
}

/**
 * Money another person brought for this patron (ticket 825 phase 10, Q160 to
 * Q162): the open total, its currency and the number of late items, the
 * payment, then the payer's receipt.
 *
 * **A view of its own that stands in for the record**, not a dialog over it:
 * the screen is turned to the person paying, so the loans, the notes and the
 * fee lines are not drawn while it shows. Its one read is the server's pay
 * view, which carries nothing else.
 *
 * **More than is owed is refused here and sends nothing**; the server refuses
 * it too, should another desk have taken money since this opened. A part is
 * taken. The payer is named only where they ask, by the tick.
 */
export default function PayForAnother({
  patronId,
  onBack,
}: PayForAnotherProps) {
  const { t } = useTranslation();
  const [receipt, setReceipt] = useState<ReceiptForAnotherOut | null>(null);
  const payment = usePayForAnother(patronId, setReceipt);

  if (receipt !== null) return <Receipt receipt={receipt} onDone={onBack} />;
  if (payment.isLoading) return <Spinner label={t("common.loading")} />;
  if (payment.owing === undefined) {
    return (
      <ErrorState
        error={payment.loadError}
        fallback={t("patronFees.couldNotLoad")}
        onRetry={payment.refetch}
      />
    );
  }
  return (
    <div className="grid gap-3 text-sm">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("payForAnother.explain")}
      </p>
      <Owing owing={payment.owing} />
      {payment.owing.owed_minor > 0 && payment.owing.currency != null ? (
        <PayForm
          owing={payment.owing}
          currency={payment.owing.currency}
          payment={payment}
          onBack={onBack}
        />
      ) : (
        <BackButton onBack={onBack} />
      )}
    </div>
  );
}

/** The total and the late items, which is all the payer is told. */
function Owing({ owing }: { owing: PayForAnotherOut }) {
  const { t, locale } = useTranslation();
  const currency = owing.currency;
  if (currency == null) return <p>{t("patronFees.notInUse")}</p>;
  return (
    <div>
      <p className="font-medium text-paper-900 dark:text-paper-100">
        {owing.owed_minor > 0
          ? t("patronFees.owed", {
              amount: formatFee(
                owing.owed_minor,
                currency,
                feeExponent(owing.currency_exponent),
                locale,
              ),
            })
          : t("patronFees.nothingOwed")}
      </p>
      {owing.late_items > 0 && (
        <p>{t("payForAnother.lateItems", { count: owing.late_items })}</p>
      )}
    </div>
  );
}

const FIELD =
  "w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700";

/** What stops a typed payment being sent, if anything. */
type Problem = "badAmount" | "overpaid" | "nameNeeded" | null;

const PROBLEM_TEXT = {
  badAmount: "patronFees.badAmount",
  overpaid: "patronFees.refused.overpaid",
  nameNeeded: "payForAnother.nameNeeded",
} as const;

/** The amount, offered as the whole total, the method, and the payer's name where asked. */
function PayForm({
  owing,
  currency,
  payment,
  onBack,
}: {
  owing: PayForAnotherOut;
  currency: string;
  payment: ReturnType<typeof usePayForAnother>;
  onBack: () => void;
}) {
  const { t, locale } = useTranslation();
  const exponent = feeExponent(owing.currency_exponent) ?? 0;
  const [typed, setTyped] = useState(
    feeForInput(owing.owed_minor, exponent, locale),
  );
  const [method, setMethod] = useState<PaymentMethod>(PaymentMethod.cash);
  const [named, setNamed] = useState(false);
  const [payer, setPayer] = useState("");
  const [problem, setProblem] = useState<Problem>(null);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const minor = parseFee(typed, exponent, locale);
    const found = problemOf(minor, owing.owed_minor, named, payer);
    setProblem(found);
    if (found === null && typeof minor === "number")
      payment.pay(minor, method, named ? payer.trim() : null);
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      <label className="block">
        <span className="block mb-1">
          {t("patronFees.amount", { currency })}
        </span>
        <input
          className={FIELD}
          inputMode="decimal"
          autoComplete="off"
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
        />
      </label>
      <label className="block">
        <span className="block mb-1">{t("patronFees.paidBy")}</span>
        <select
          className={FIELD}
          value={method}
          onChange={(event) => setMethod(event.target.value as PaymentMethod)}
        >
          {PAYMENT_METHODS.map((option) => (
            <option key={option} value={option}>
              {t(methodKey(option))}
            </option>
          ))}
        </select>
      </label>
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={named}
          onChange={(event) => setNamed(event.target.checked)}
        />
        {t("payForAnother.named")}
      </label>
      {named && (
        <label className="block">
          <span className="block mb-1">{t("payForAnother.payerName")}</span>
          <input
            className={FIELD}
            autoComplete="off"
            maxLength={120}
            value={payer}
            onChange={(event) => setPayer(event.target.value)}
          />
        </label>
      )}
      {problem !== null && (
        <p
          role="alert"
          className="text-xs text-danger-600 dark:text-danger-300"
        >
          {t(PROBLEM_TEXT[problem])}
        </p>
      )}
      {payment.error != null && (
        <ErrorState
          error={wordedRefusal(payment.error, t)}
          fallback={t("patronFees.couldNotPay")}
        />
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="secondary" onClick={onBack}>
          {t("payForAnother.back")}
        </Button>
        <Button type="submit" disabled={payment.isPaying}>
          {payment.isPaying ? t("patronFees.paying") : t("patronFees.pay")}
        </Button>
      </div>
    </form>
  );
}

/**
 * Why a typed payment cannot go, or null: an amount that is not a positive
 * one in the currency's decimals, one above the total, or a tick with no name.
 */
function problemOf(
  minor: ReturnType<typeof parseFee>,
  owedMinor: number,
  named: boolean,
  payer: string,
): Problem {
  if (typeof minor !== "number" || minor <= 0) return "badAmount";
  if (minor > owedMinor) return "overpaid";
  if (named && payer.trim() === "") return "nameNeeded";
  return null;
}

function BackButton({ onBack }: { onBack: () => void }) {
  const { t } = useTranslation();
  return (
    <div className="flex justify-end">
      <Button type="button" variant="secondary" onClick={onBack}>
        {t("payForAnother.back")}
      </Button>
    </div>
  );
}

/**
 * The payer's receipt, to read and to print: the library, the receipt number,
 * the patron as surname and initial, the day, the amount, and the payer where
 * they asked to be named (Q161). **No title, no card digit and no fee line**:
 * the server sends none, since the paper leaves with someone who is not the
 * patron. `data-print-alone` keeps the record out of the print.
 */
function Receipt({
  receipt,
  onDone,
}: {
  receipt: ReceiptForAnotherOut;
  onDone: () => void;
}) {
  const { t, locale } = useTranslation();
  return (
    <div className="grid gap-3">
      <div
        data-print-alone
        className="rounded-xl border border-paper-300 p-4 text-sm text-paper-900 dark:border-paper-600 dark:text-paper-100"
      >
        <p className="text-base font-semibold">{receipt.library}</p>
        <h3 className="font-semibold">
          {t("patronReceipt.number", { id: receipt.id })}
        </h3>
        <p className="text-xs">{numericDate(receipt.taken_at, locale)}</p>
        <p className="mt-1">
          {t("payForAnother.paidFor", { payee: receipt.payee })}
        </p>
        {receipt.payer_name != null && (
          <p>{t("payForAnother.from", { payer: receipt.payer_name })}</p>
        )}
        <p className="mt-3 flex justify-between font-semibold">
          <span>{t("patronReceipt.total")}</span>
          <span>{receiptTotal(receipt, locale)}</span>
        </p>
      </div>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="secondary" onClick={onDone}>
          {t("payForAnother.back")}
        </Button>
        <Button type="button" onClick={() => window.print()}>
          {t("patronReceipt.print")}
        </Button>
      </div>
    </div>
  );
}

function receiptTotal(receipt: ReceiptForAnotherOut, locale: Locale): string {
  return formatFee(
    receipt.total_minor,
    receipt.currency,
    receipt.currency_exponent,
    locale,
  );
}
