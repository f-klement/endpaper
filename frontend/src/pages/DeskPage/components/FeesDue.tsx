import { useState, type FormEvent } from "react";

import {
  PaymentMethod,
  type Locale,
  type PatronFeesOut,
} from "../../../api/generated/model";
import { Button, errorText } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { useDeskBill, useDeskPayment } from "../hooks";

const METHODS: { method: PaymentMethod; label: MessageKey }[] = [
  { method: PaymentMethod.cash, label: "desk.fees.method.cash" },
  { method: PaymentMethod.card, label: "desk.fees.method.card" },
  { method: PaymentMethod.transfer, label: "desk.fees.method.transfer" },
  { method: PaymentMethod.other, label: "desk.fees.method.other" },
];

/**
 * The fees due mark of a held card, and the payment panel it opens.
 *
 * **The mark carries no amount and no name**: the counter screen faces the
 * queue, so it says only that fees are due. The amount shows in the panel,
 * which the desk opens on purpose and closes again.
 */
export default function FeesDue({
  patronId,
  onPaid,
}: {
  patronId: number;
  /** Called once a payment is taken, so the mark is read again. */
  onPaid: () => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <div className="space-y-2">
      <p role="status" className="flex items-center gap-2 text-sm">
        <span className="rounded bg-amber-100 px-2 py-0.5 font-medium text-amber-900">
          {t("desk.fees.due")}
        </span>
        {!open && (
          <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
            {t("desk.fees.open")}
          </Button>
        )}
      </p>
      {open && (
        <PaymentPanel
          patronId={patronId}
          onClose={() => setOpen(false)}
          onPaid={() => {
            setOpen(false);
            onPaid();
          }}
        />
      )}
    </div>
  );
}

/** What is owed, and one payment against it. Cancel sends nothing. */
function PaymentPanel({
  patronId,
  onClose,
  onPaid,
}: {
  patronId: number;
  onClose: () => void;
  onPaid: () => void;
}) {
  const { t } = useTranslation();
  const { bill, isLoading, error } = useDeskBill(patronId);
  return (
    <section
      aria-label={t("desk.fees.panel")}
      className="space-y-2 rounded-lg border border-paper-300 p-3"
    >
      {isLoading && <p>{t("desk.fees.loading")}</p>}
      {error !== null && <p role="alert">{t("desk.fees.billFailed")}</p>}
      {bill !== undefined && (
        <PaymentForm
          bill={bill}
          patronId={patronId}
          onPaid={onPaid}
          onClose={onClose}
        />
      )}
      {bill === undefined && (
        <Button size="sm" variant="ghost" onClick={onClose}>
          {t("desk.fees.cancel")}
        </Button>
      )}
    </section>
  );
}

function PaymentForm({
  bill,
  patronId,
  onPaid,
  onClose,
}: {
  bill: PatronFeesOut;
  patronId: number;
  onPaid: () => void;
  onClose: () => void;
}) {
  const { t, locale } = useTranslation();
  const exponent = exponentOf(bill);
  const currency = currencyOf(bill);
  const [amount, setAmount] = useState(() =>
    asTyped(bill.owed_minor, exponent),
  );
  const [method, setMethod] = useState<PaymentMethod>(PaymentMethod.cash);
  const [invalid, setInvalid] = useState(false);
  const payment = useDeskPayment(patronId, onPaid);

  function submit(event: FormEvent) {
    event.preventDefault();
    const minor = parseAmount(amount, exponent);
    setInvalid(minor === undefined);
    if (minor !== undefined) payment.pay(minor, method);
  }

  return (
    <form onSubmit={submit} className="space-y-2">
      <p>
        {t("desk.fees.owed", {
          amount: formatOwed(bill.owed_minor, currency, exponent, locale),
        })}
      </p>
      <label className="block">
        <span className="text-sm">{t("desk.fees.amount")}</span>
        <input
          className="w-full rounded-lg border border-paper-300 p-2"
          inputMode="decimal"
          value={amount}
          onChange={(event) => setAmount(event.target.value)}
          autoComplete="off"
        />
      </label>
      <label className="block">
        <span className="text-sm">{t("desk.fees.method")}</span>
        <select
          className="w-full rounded-lg border border-paper-300 p-2"
          value={method}
          onChange={(event) => setMethod(event.target.value as PaymentMethod)}
        >
          {METHODS.map((entry) => (
            <option key={entry.method} value={entry.method}>
              {t(entry.label)}
            </option>
          ))}
        </select>
      </label>
      {invalid && <p role="alert">{t("desk.fees.invalidAmount")}</p>}
      {payment.error !== null && (
        <p role="alert">{errorText(payment.error, t("desk.fees.failed"), t)}</p>
      )}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={payment.isPaying}>
          {t("desk.fees.pay")}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onClose}>
          {t("desk.fees.cancel")}
        </Button>
      </div>
    </form>
  );
}

// The four helpers below count a fee in its currency's own minor unit, with
// the exponent the bill carries, where `lib/money`'s `formatTotal` assumes
// hundredths and would print a three decimal currency a tenth short. They
// stand in for the fee helpers the patron record's Fees box brings to
// `lib/money`, and give way to them once both are merged.

/** The bill's currency, or the first fee's where the library has none chosen. */
function currencyOf(bill: PatronFeesOut): string {
  return bill.currency ?? bill.fees[0]?.currency ?? "EUR";
}

function exponentOf(bill: PatronFeesOut): number {
  return bill.currency_exponent ?? 2;
}

function formatOwed(
  minor: number,
  currency: string,
  exponent: number,
  locale: Locale,
): string {
  const value = minor / 10 ** exponent;
  try {
    return new Intl.NumberFormat(locale, {
      style: "currency",
      currency,
      currencyDisplay: "code",
      minimumFractionDigits: exponent,
      maximumFractionDigits: exponent,
    }).format(value);
  } catch {
    return `${value.toFixed(exponent)} ${currency}`;
  }
}

function asTyped(minor: number, exponent: number): string {
  return (minor / 10 ** exponent).toFixed(exponent);
}

/**
 * A typed amount as a positive count of minor units, or undefined where it is
 * empty, zero, or more precise than the currency. Read on the string's own
 * digits, so "8.29" cannot come out as 828; a comma is a decimal point.
 */
function parseAmount(raw: string, exponent: number): number | undefined {
  const match = /^(\d+)(?:\.(\d*))?$/.exec(raw.trim().replace(",", "."));
  if (match === null) return undefined;
  const fraction = match[2] ?? "";
  if (fraction.length > exponent) return undefined;
  const minor = Number(match[1] + fraction.padEnd(exponent, "0"));
  return Number.isSafeInteger(minor) && minor > 0 ? minor : undefined;
}
