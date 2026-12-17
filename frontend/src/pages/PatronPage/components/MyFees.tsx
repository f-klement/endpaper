import {
  FeeKind,
  FeePer,
  type Locale,
  type PatronFeeOut,
  type PatronFeeTermsOut,
  type PatronLateLoanOut,
  type PatronOwnFeesOut,
  type PatronReceiptOut,
  type PatronRefundOut,
} from "../../../api/generated/model";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation, type MessageKey, type Translate } from "../../../i18n";
import { longMonthDate } from "../../../lib/date";
import { feeExponent, formatFee } from "../../../lib/money";
import { usePatronOwnFees } from "../hooks";

const HEADING =
  "text-sm font-semibold uppercase tracking-wide text-paper-600 dark:text-paper-400";
const QUIET = "text-sm text-paper-600 dark:text-paper-400";

/**
 * An amount as this screen writes it. The library's exponent applies to its
 * own currency alone; a receipt in a currency the library has since left is
 * written with `Intl`'s digits for its code (`formatFee`).
 */
type Money = (minor: number, currency: string) => string;

function moneyOf(fees: PatronOwnFeesOut, locale: Locale): Money {
  const exponent = feeExponent(fees.currency_exponent);
  return (minor, currency) =>
    formatFee(
      minor,
      currency,
      currency === fees.currency ? exponent : null,
      locale,
    );
}

/** Whether the answer holds anything a patron would read: never in a household. */
function hasAnything(fees: PatronOwnFeesOut): boolean {
  return (
    fees.currency !== null ||
    fees.fees.length > 0 ||
    fees.receipts.length > 0 ||
    fees.refunds.length > 0
  );
}

/**
 * The signed in patron's own fees: the balance, why renewing and asking wait
 * at the library's limit, each fee with what was paid or waived on it, what
 * each late loan has built up so far under which terms, the receipts and the
 * refunds. **The amounts in this screen's own language**, which at a Lectern is
 * the Lectern's.
 *
 * **Never who took a payment or waived a fee, and never a category's name**
 * (Q144): the server sends neither, and nothing here asks for them. Drawn by
 * nothing when fees were never in use.
 *
 * **A refund, due or given, is told at a Lectern without its figure** (844
 * design section 8): the note asks the patron to see the desk, and a fee
 * touched by a refund shows no amount at all, nor does a receipt that paid it,
 * since what was paid on a found replacement is the refund (`hiddenFeeIds`).
 * Each refund given shows its date and method alone. At home every amount is
 * drawn.
 */
export default function MyFees({
  signedIn,
  atLectern = false,
}: {
  signedIn: boolean;
  atLectern?: boolean;
}) {
  const { t, locale } = useTranslation();
  const { fees, error } = usePatronOwnFees(signedIn);

  if (fees === undefined) {
    return error != null ? (
      <ErrorState error={error} fallback={t("patron.fees.couldNotLoad")} />
    ) : (
      <Spinner label={t("common.loading")} />
    );
  }
  if (!hasAnything(fees)) return null;
  const money = moneyOf(fees, locale);
  const hidden = hiddenFeeIds(fees, atLectern);
  return (
    <section className="space-y-3">
      <h3 className={HEADING}>{t("patronFees.title")}</h3>
      <Balance fees={fees} money={money} />
      <RefundDue fees={fees.fees} />
      <FeeList fees={fees.fees} money={money} hidden={hidden} />
      <LateLoans late={fees.late} money={money} currency={fees.currency} />
      <Receipts receipts={fees.receipts} money={money} hidden={hidden} />
      <Refunds refunds={fees.refunds} money={money} atLectern={atLectern} />
    </section>
  );
}

/**
 * The fees whose amounts this screen leaves out: at a Lectern, every fee with
 * money due back or with a refund given, voided or not; at home, none.
 * Leaving out the refunds given would let a fee refunded in full show its paid
 * part, which is the refund.
 */
function hiddenFeeIds(
  fees: PatronOwnFeesOut,
  atLectern: boolean,
): ReadonlySet<number> {
  if (!atLectern) return new Set();
  const due = fees.fees.filter((fee) => fee.refund_due_minor > 0);
  return new Set([
    ...due.map((fee) => fee.id),
    ...fees.refunds.map((refund) => refund.fee_id),
  ]);
}

function Balance({ fees, money }: { fees: PatronOwnFeesOut; money: Money }) {
  const { t } = useTranslation();
  const owed =
    fees.owed_minor > 0 && fees.currency !== null
      ? t("patronFees.owed", { amount: money(fees.owed_minor, fees.currency) })
      : t("patronFees.nothingOwed");
  return (
    <>
      <p className="text-sm font-semibold text-paper-900 dark:text-paper-100">
        {owed}
      </p>
      {fees.blocked && (
        <p className="text-sm font-medium text-danger-600 dark:text-danger-300">
          {t("patron.fees.blocked")}
        </p>
      )}
    </>
  );
}

/** "A refund is due to you", while any fee has money due back, with no figure. */
function RefundDue({ fees }: { fees: PatronFeeOut[] }) {
  const { t } = useTranslation();
  if (!fees.some((fee) => fee.refund_due_minor > 0)) return null;
  return (
    <p className="text-sm font-medium text-paper-900 dark:text-paper-100">
      {t("patronFees.refundDue")}
    </p>
  );
}

/** What a fee is for, by kind, untitled where the copy is gone or forgotten. */
const FEE_WHAT: Record<
  FeeKind,
  { titled: MessageKey | null; untitled: MessageKey }
> = {
  [FeeKind.overdue]: {
    titled: "patronFees.overdue",
    untitled: "patronFees.overdueUntitled",
  },
  [FeeKind.replacement]: {
    titled: "patronFees.replacementOf",
    untitled: "patronFees.replacement",
  },
  [FeeKind.processing]: {
    titled: "patronFees.processingOf",
    untitled: "patronFees.processing",
  },
  [FeeKind.card_fee]: { titled: null, untitled: "patronFees.cardFee" },
  [FeeKind.manual]: { titled: null, untitled: "patron.fees.manual" },
};

export function feeWhat(fee: PatronFeeOut, t: Translate): string {
  const words = FEE_WHAT[fee.kind];
  return words.titled !== null && fee.title !== null
    ? t(words.titled, { title: fee.title })
    : t(words.untitled);
}

function FeeList({
  fees,
  money,
  hidden,
}: {
  fees: PatronFeeOut[];
  money: Money;
  hidden: ReadonlySet<number>;
}) {
  if (fees.length === 0) return null;
  return (
    <ul className="space-y-3">
      {fees.map((fee) => (
        <Fee
          key={fee.id}
          fee={fee}
          money={money}
          figures={!hidden.has(fee.id)}
        />
      ))}
    </ul>
  );
}

function Fee({
  fee,
  money,
  figures,
}: {
  fee: PatronFeeOut;
  money: Money;
  figures: boolean;
}) {
  const { t, locale } = useTranslation();
  const date = longMonthDate(fee.charged_at, locale);
  return (
    <li className="space-y-0.5">
      <p className="text-sm font-semibold text-paper-900 dark:text-paper-100">
        {feeWhat(fee, t)}
      </p>
      <p className={QUIET}>
        {figures
          ? t("patron.fees.charged", {
              date,
              amount: money(fee.amount_minor, fee.currency),
            })
          : t("patron.fees.chargedOn", { date })}
      </p>
      {fee.late_days !== null && (
        <p className={QUIET}>
          {t("patronFees.days", {
            late: fee.late_days,
            charged: fee.charged_days ?? fee.late_days,
          })}
        </p>
      )}
      <p className={QUIET}>{settledText(fee, money, figures, t)}</p>
    </li>
  );
}

/**
 * "0.50 EUR paid, 1.00 EUR waived, 1.00 EUR left", naming only what is not 0.
 * Without `figures`, a fee touched by a refund at a Lectern (`hiddenFeeIds`),
 * it names no amount: the paid part would show the refund all the same.
 */
function settledText(
  fee: PatronFeeOut,
  money: Money,
  figures: boolean,
  t: Translate,
): string {
  if (!figures) return t("patron.fees.settled");
  const parts: [number, MessageKey][] = [
    [fee.paid_minor, "patron.fees.paid"],
    [fee.forgiven_minor, "patron.fees.waived"],
    [fee.owed_minor, "patron.fees.left"],
    [fee.refund_due_minor, "patronFees.dueBack"],
  ];
  const named = parts
    .filter(([minor]) => minor > 0)
    .map(([minor, key]) => t(key, { amount: money(minor, fee.currency) }));
  return named.length > 0 ? named.join(", ") : t("patron.fees.settled");
}

function LateLoans({
  late,
  money,
  currency,
}: {
  late: PatronLateLoanOut[];
  money: Money;
  currency: string | null;
}) {
  const { t } = useTranslation();
  if (late.length === 0 || currency === null) return null;
  const amount = (minor: number) => money(minor, currency);
  return (
    <div className="space-y-2">
      <h4 className={HEADING}>{t("patron.fees.late")}</h4>
      <ul className="space-y-3">
        {late.map((loan) => (
          <li key={loan.loan_id} className="space-y-0.5">
            <p className="text-sm font-semibold text-paper-900 dark:text-paper-100">
              {loan.title ?? t("patron.loans.removed")}
            </p>
            <p className={QUIET}>
              {t("patron.fees.soFar", { amount: amount(loan.so_far_minor) })}
            </p>
            <p className={QUIET}>{termsText(loan.terms, amount, t)}</p>
          </li>
        ))}
      </ul>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("patron.fees.soFarExplain")}
      </p>
    </div>
  );
}

/**
 * A loan's terms as one phrase, the effects only (Q144): "0.50 EUR a day,
 * first 3 days free, at most 5.00 EUR". Never the category they come from.
 */
function termsText(
  terms: PatronFeeTermsOut,
  amount: (minor: number) => string,
  t: Translate,
): string {
  if (terms.amount_minor === null) return t("fees.rules.free");
  const parts = [
    t(terms.per === FeePer.week ? "fees.rules.perWeek" : "fees.rules.perDay", {
      amount: amount(terms.amount_minor),
    }),
    ...graceText(terms.grace_days ?? 0, t),
  ];
  if (terms.cap_minor !== null) {
    parts.push(t("fees.rules.cap", { amount: amount(terms.cap_minor) }));
  }
  if (terms.skips_closed_days) parts.push(t("fees.rules.skipClosed"));
  return parts.join(", ");
}

function graceText(grace: number, t: Translate): string[] {
  if (grace === 1) return [t("fees.rules.graceOne")];
  return grace > 1 ? [t("fees.rules.grace", { count: grace })] : [];
}

const METHOD: Record<PatronReceiptOut["method"], MessageKey> = {
  cash: "patronFees.method.cash",
  card: "patronFees.method.card",
  transfer: "patronFees.method.transfer",
  other: "patronFees.method.other",
};

function Receipts({
  receipts,
  money,
  hidden,
}: {
  receipts: PatronReceiptOut[];
  money: Money;
  hidden: ReadonlySet<number>;
}) {
  const { t, locale } = useTranslation();
  if (receipts.length === 0) return null;
  return (
    <div className="space-y-1">
      <h4 className={HEADING}>{t("patronFees.receipts")}</h4>
      <ul>
        {receipts.map((receipt) => (
          <li key={receipt.id} className={QUIET}>
            {receiptText(receipt, money, hidden, t, locale)}
            <Voided at={receipt.voided_at} />
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * A receipt, its total left out where any line paid a fee in `hidden`: the
 * total of a receipt that paid a found replacement alone is the refund, and
 * one paying it among others gives it away less the others' paid parts.
 */
function receiptText(
  receipt: PatronReceiptOut,
  money: Money,
  hidden: ReadonlySet<number>,
  t: Translate,
  locale: Locale,
): string {
  const words = {
    id: receipt.id,
    date: longMonthDate(receipt.taken_at, locale),
    method: t(METHOD[receipt.method]),
  };
  return receipt.lines.some((line) => hidden.has(line.fee_id))
    ? t("patronFees.receiptLineAtLectern", words)
    : t("patronFees.receiptLine", {
        ...words,
        total: money(receipt.total_minor, receipt.currency),
      });
}

function Refunds({
  refunds,
  money,
  atLectern,
}: {
  refunds: PatronRefundOut[];
  money: Money;
  atLectern: boolean;
}) {
  const { t, locale } = useTranslation();
  if (refunds.length === 0) return null;
  return (
    <div className="space-y-1">
      <h4 className={HEADING}>{t("patronFees.refunds")}</h4>
      <ul>
        {refunds.map((refund) => (
          <li key={refund.id} className={QUIET}>
            {refundText(refund, money, atLectern, t, locale)}
            <Voided at={refund.voided_at} />
          </li>
        ))}
      </ul>
    </div>
  );
}

/** A refund given, its amount left out at a Lectern (`MyFees`). */
function refundText(
  refund: PatronRefundOut,
  money: Money,
  atLectern: boolean,
  t: Translate,
  locale: Locale,
): string {
  const date = longMonthDate(refund.given_at, locale);
  const method = t(METHOD[refund.method]);
  return atLectern
    ? t("patronFees.refundLineAtLectern", { date, method })
    : t("patronFees.refundLine", {
        date,
        amount: money(refund.amount_minor, refund.currency),
        method,
      });
}

function Voided({ at }: { at: string | null }) {
  const { t } = useTranslation();
  return at === null ? null : <>, {t("patronFees.voided")}</>;
}
