import { useState, type FormEvent } from "react";

import {
  PaymentMethod,
  type FeeOut,
  type Locale,
  type PatronFeesOut,
  type PatronOut,
  type ReceiptOut,
  type RefundOut,
} from "../../../api/generated/model";
import { Button, ErrorState, Modal, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import {
  feeExponent,
  feeForInput,
  formatFee,
  parseFee,
} from "../../../lib/money";
import {
  useFeeJudgements,
  usePatronFees,
  usePayment,
  useRefund,
  type UseFeeJudgementsResult,
} from "../hooks";
import { patronFullName } from "../../types";
import {
  feeTitle,
  methodKey,
  PAYMENT_METHODS,
  refundRefusal,
  wordedRefusal,
} from "../types";
import ReceiptPrint from "./ReceiptPrint";

interface FeesBoxProps {
  patron: PatronOut;
  /**
   * Whether this session may waive, charge by hand and void: an admin's own,
   * never a joined station. **A station may take money but not forgive it**;
   * the server refuses the three to a station whatever this offers, and this
   * keeps the desk from offering a button that can only be refused.
   */
  mayJudge: boolean;
}

/**
 * The patron's fees as the desk sees them: the balance, each open fee, the
 * receipts, and taking a payment; for an admin's own session, waiving a fee,
 * charging one by hand and voiding a receipt, each with a reason.
 *
 * **Closed until asked for**, so a search lists patrons without reading a
 * bill per row (`usePatronFees`).
 */
export default function FeesBox({ patron, mayJudge }: FeesBoxProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <section className="mt-3 border-t border-paper-200 pt-2 dark:border-paper-700">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="text-xs font-medium text-paper-700 dark:text-paper-300">
          {t("patronFees.title")}
        </h3>
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="text-xs text-paper-600 hover:underline dark:text-paper-400"
        >
          {t(open ? "patronFees.hide" : "patronFees.show")}
        </button>
      </div>
      {open && <Ledger patron={patron} mayJudge={mayJudge} />}
    </section>
  );
}

/** Which dialog is over the box. */
type Dialog =
  | { kind: "none" }
  | { kind: "pay" }
  | { kind: "charge" }
  | { kind: "waive"; fee: FeeOut }
  | { kind: "void"; receipt: ReceiptOut }
  | { kind: "receipt"; receipt: ReceiptOut }
  | { kind: "refund"; fee: FeeOut }
  | { kind: "voidRefund"; refund: RefundOut };

/** The bill once read: loading, its error, fees not in use, or the bill. */
function Ledger({ patron, mayJudge }: FeesBoxProps) {
  const { t } = useTranslation();
  const fees = usePatronFees(patron.id);
  const judgements = useFeeJudgements(patron.id);
  const [dialog, setDialog] = useState<Dialog>({ kind: "none" });
  const show = (next: Dialog) => {
    judgements.reset();
    setDialog(next);
  };

  if (fees.isLoading) return <Spinner label={t("common.loading")} />;
  // The bill once held stays when a refetch fails: the error state here would
  // unmount whatever dialog is open, a receipt to print or a payment's key.
  if (fees.ledger === undefined) {
    return (
      <ErrorState
        error={fees.error}
        fallback={t("patronFees.couldNotLoad")}
        onRetry={fees.refetch}
      />
    );
  }
  const ledger = fees.ledger;
  if (!inUse(ledger)) {
    return (
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("patronFees.notInUse")}
      </p>
    );
  }
  return (
    <>
      <Bill
        ledger={ledger}
        mayJudge={mayJudge}
        onShow={show}
        busy={judgements.isBusy}
      />
      <OpenDialog
        dialog={dialog}
        patron={patron}
        ledger={ledger}
        judgements={judgements}
        onShow={setDialog}
      />
    </>
  );
}

/** Whether this library has ever charged: a currency set, or a fee or receipt kept. */
function inUse(ledger: PatronFeesOut): boolean {
  return (
    ledger.currency != null ||
    ledger.fees.length > 0 ||
    ledger.receipts.length > 0
  );
}

/** The exponent for amounts in `currency`, where it is the library's own. */
function exponentFor(ledger: PatronFeesOut, currency: string): number | null {
  return currency === ledger.currency
    ? feeExponent(ledger.currency_exponent)
    : null;
}

/** The balance, the open fees, the actions and the receipts. */
function Bill({
  ledger,
  mayJudge,
  onShow,
  busy,
}: {
  ledger: PatronFeesOut;
  mayJudge: boolean;
  onShow: (dialog: Dialog) => void;
  busy: boolean;
}) {
  const { t, locale } = useTranslation();
  const money = (minor: number, currency: string) =>
    formatFee(minor, currency, exponentFor(ledger, currency), locale);
  const open = ledger.fees.filter((fee) => fee.owed_minor > 0);
  const currency = ledger.currency;

  return (
    <div className="text-sm mt-1">
      <p className="font-medium text-paper-900 dark:text-paper-100">
        {ledger.owed_minor > 0 && currency != null
          ? t("patronFees.owed", {
              amount: money(ledger.owed_minor, currency),
            })
          : t("patronFees.nothingOwed")}
      </p>
      <ul className="mt-1 space-y-1">
        {open.map((fee) => (
          <li key={fee.id} className="flex flex-wrap items-baseline gap-2">
            <span>{feeTitle(fee, t)}</span>
            <span className="text-xs text-paper-600 dark:text-paper-400">
              {t("patronFees.left", {
                owed: money(fee.owed_minor, fee.currency),
                amount: money(fee.amount_minor, fee.currency),
              })}
            </span>
            {mayJudge && (
              <LinkButton
                label={t("patronFees.waive")}
                disabled={busy}
                onClick={() => onShow({ kind: "waive", fee })}
              />
            )}
          </li>
        ))}
      </ul>
      <DueBack fees={ledger.fees} money={money} busy={busy} onShow={onShow} />
      {currency != null && (
        <div className="flex flex-wrap gap-3 mt-2 text-xs">
          {ledger.owed_minor > 0 && (
            <LinkButton
              label={t("patronFees.takePayment")}
              onClick={() => onShow({ kind: "pay" })}
            />
          )}
          {mayJudge && (
            <LinkButton
              label={t("patronFees.addCharge")}
              disabled={busy}
              onClick={() => onShow({ kind: "charge" })}
            />
          )}
        </div>
      )}
      <Receipts
        receipts={ledger.receipts}
        money={money}
        mayJudge={mayJudge}
        busy={busy}
        onShow={onShow}
      />
      <Refunds
        refunds={ledger.refunds}
        money={money}
        mayJudge={mayJudge}
        busy={busy}
        onShow={onShow}
      />
    </div>
  );
}

/**
 * Each found copy's paid replacement with money still due back, and giving it
 * back. Offered to whoever reads this box, which only the admin's register
 * draws (`PatronsPage`): an admin's own session or a station an admin
 * joined, both of which may give a refund (Q187, Q233). A member's desk
 * never draws it, and the server refuses a member's own session.
 */
function DueBack({
  fees,
  money,
  busy,
  onShow,
}: {
  fees: FeeOut[];
  money: (minor: number, currency: string) => string;
  busy: boolean;
  onShow: (dialog: Dialog) => void;
}) {
  const { t } = useTranslation();
  const due = fees.filter((fee) => (fee.refund_due_minor ?? 0) > 0);
  if (due.length === 0) return null;
  return (
    <ul className="mt-1 space-y-1">
      {due.map((fee) => (
        <li key={fee.id} className="flex flex-wrap items-baseline gap-2">
          <span>{feeTitle(fee, t)}</span>
          <span className="text-xs text-paper-600 dark:text-paper-400">
            {t("patronFees.dueBack", {
              amount: money(fee.refund_due_minor ?? 0, fee.currency),
            })}
          </span>
          <LinkButton
            label={t("patronFees.giveRefund")}
            disabled={busy}
            onClick={() => onShow({ kind: "refund", fee })}
          />
        </li>
      ))}
    </ul>
  );
}

/** The refunds given, each voidable once in an admin's own session. */
function Refunds({
  refunds,
  money,
  mayJudge,
  busy,
  onShow,
}: {
  refunds: RefundOut[];
  money: (minor: number, currency: string) => string;
  mayJudge: boolean;
  busy: boolean;
  onShow: (dialog: Dialog) => void;
}) {
  const { t, locale } = useTranslation();
  if (refunds.length === 0) return null;
  return (
    <>
      <h4 className="text-xs font-medium text-paper-700 mt-2 dark:text-paper-300">
        {t("patronFees.refunds")}
      </h4>
      <ul className="space-y-1">
        {refunds.map((refund) => (
          <li key={refund.id} className="flex flex-wrap items-baseline gap-2">
            <span className={refund.voided_at != null ? "line-through" : ""}>
              {t("patronFees.refundLine", {
                date: numericDate(refund.given_at, locale),
                amount: money(refund.amount_minor, refund.currency),
                method: t(methodKey(refund.method)),
              })}
            </span>
            {refund.voided_at != null && (
              <span className="text-xs text-danger-600 dark:text-danger-300">
                {t("patronFees.voided")}
              </span>
            )}
            {mayJudge && refund.voided_at == null && (
              <LinkButton
                label={t("patronFees.void")}
                danger
                disabled={busy}
                onClick={() => onShow({ kind: "voidRefund", refund })}
              />
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

/** The receipts kept, each printable, and voidable in an admin's own session. */
function Receipts({
  receipts,
  money,
  mayJudge,
  busy,
  onShow,
}: {
  receipts: ReceiptOut[];
  money: (minor: number, currency: string) => string;
  mayJudge: boolean;
  busy: boolean;
  onShow: (dialog: Dialog) => void;
}) {
  const { t, locale } = useTranslation();
  if (receipts.length === 0) return null;
  return (
    <>
      <h4 className="text-xs font-medium text-paper-700 mt-2 dark:text-paper-300">
        {t("patronFees.receipts")}
      </h4>
      <ul className="space-y-1">
        {receipts.map((receipt) => (
          <li key={receipt.id} className="flex flex-wrap items-baseline gap-2">
            <span className={receipt.voided_at != null ? "line-through" : ""}>
              {t("patronFees.receiptLine", {
                id: receipt.id,
                date: numericDate(receipt.taken_at, locale),
                total: money(receipt.total_minor, receipt.currency),
                method: t(methodKey(receipt.method)),
              })}
            </span>
            {receipt.voided_at != null && (
              <span className="text-xs text-danger-600 dark:text-danger-300">
                {t("patronFees.voided")}
              </span>
            )}
            <LinkButton
              label={t("patronFees.print")}
              onClick={() => onShow({ kind: "receipt", receipt })}
            />
            {mayJudge && receipt.voided_at == null && (
              <LinkButton
                label={t("patronFees.void")}
                danger
                disabled={busy}
                onClick={() => onShow({ kind: "void", receipt })}
              />
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

/** Whichever dialog is open over the box, or nothing. */
function OpenDialog({
  dialog,
  patron,
  ledger,
  judgements,
  onShow,
}: {
  dialog: Dialog;
  patron: PatronOut;
  ledger: PatronFeesOut;
  judgements: UseFeeJudgementsResult;
  onShow: (dialog: Dialog) => void;
}) {
  const close = () => onShow({ kind: "none" });
  switch (dialog.kind) {
    case "none":
      return null;
    case "pay":
      return (
        <PayDialog
          patron={patron}
          ledger={ledger}
          onPaid={(receipt) => onShow({ kind: "receipt", receipt })}
          onClose={close}
        />
      );
    case "refund":
      return (
        <RefundDialog
          patron={patron}
          ledger={ledger}
          fee={dialog.fee}
          onClose={close}
        />
      );
    case "receipt":
      return (
        <ReceiptPrint
          receipt={dialog.receipt}
          exponent={exponentFor(ledger, dialog.receipt.currency)}
          onClose={close}
        />
      );
    default:
      return (
        <JudgementDialog
          dialog={dialog}
          patron={patron}
          ledger={ledger}
          judgements={judgements}
          onClose={close}
        />
      );
  }
}

/** The dialog for a judgement with a reason: a waive, a charge, or a receipt's or a refund's void. */
function JudgementDialog({
  dialog,
  patron,
  ledger,
  judgements,
  onClose,
}: {
  dialog: Extract<Dialog, { kind: "waive" | "charge" | "void" | "voidRefund" }>;
  patron: PatronOut;
  ledger: PatronFeesOut;
  judgements: UseFeeJudgementsResult;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  switch (dialog.kind) {
    case "waive":
      return (
        <WaiveDialog
          fee={dialog.fee}
          ledger={ledger}
          judgements={judgements}
          onClose={onClose}
        />
      );
    case "charge":
      return (
        <ChargeDialog
          patron={patron}
          ledger={ledger}
          judgements={judgements}
          onClose={onClose}
        />
      );
    case "void":
      return (
        <ReasonDialog
          title={t("patronFees.voidTitle", { id: dialog.receipt.id })}
          explain={t("patronFees.voidExplain")}
          submitLabel={t("patronFees.void")}
          judgements={judgements}
          onSubmit={(_, reason) =>
            judgements.voidReceipt(dialog.receipt.id, { reason }, onClose)
          }
          onClose={onClose}
        />
      );
    case "voidRefund":
      return (
        <ReasonDialog
          title={t("patronFees.voidRefundTitle")}
          explain={t("patronFees.voidRefundExplain")}
          submitLabel={t("patronFees.void")}
          judgements={judgements}
          onSubmit={(_, reason) =>
            judgements.voidRefund(dialog.refund.id, { reason }, onClose)
          }
          onClose={onClose}
        />
      );
  }
}

/** The ledger's currency and exponent, as a judgement's amount field reads them. */
function ledgerMoney(ledger: PatronFeesOut): {
  currency: string;
  exponent: number;
} {
  return {
    currency: ledger.currency ?? "",
    exponent: feeExponent(ledger.currency_exponent) ?? 0,
  };
}

/** Waive a fee, whole or in part: an empty amount waives what is left. */
function WaiveDialog({
  fee,
  ledger,
  judgements,
  onClose,
}: {
  fee: FeeOut;
  ledger: PatronFeesOut;
  judgements: UseFeeJudgementsResult;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const { currency, exponent } = ledgerMoney(ledger);
  return (
    <ReasonDialog
      title={t("patronFees.waiveTitle")}
      explain={feeTitle(fee, t)}
      amount={{
        label: t("patronFees.waiveAmount", { currency }),
        required: false,
        exponent,
      }}
      submitLabel={t("patronFees.waive")}
      judgements={judgements}
      onSubmit={(amount, reason) =>
        judgements.waive(
          fee.id,
          { amount_minor: amount ?? null, reason },
          onClose,
        )
      }
      onClose={onClose}
    />
  );
}

/** Charge the patron by hand: the amount is required. */
function ChargeDialog({
  patron,
  ledger,
  judgements,
  onClose,
}: {
  patron: PatronOut;
  ledger: PatronFeesOut;
  judgements: UseFeeJudgementsResult;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const { currency, exponent } = ledgerMoney(ledger);
  return (
    <ReasonDialog
      title={t("patronFees.chargeTitle", { name: patronFullName(patron) })}
      amount={{
        label: t("patronFees.amount", { currency }),
        required: true,
        exponent,
      }}
      submitLabel={t("patronFees.addCharge")}
      judgements={judgements}
      onSubmit={(amount, reason) =>
        judgements.charge({ amount_minor: amount ?? 0, reason }, onClose)
      }
      onClose={onClose}
    />
  );
}

const FIELD =
  "w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700";

/**
 * Take a payment: the amount, offered as what is owed, and the method.
 *
 * **Cancel sends nothing, and Pay sends one request with its key**: the key is
 * `usePayment`'s, made as this dialog opens, so a double click or a retry
 * after a failure is one receipt. A typo is caught here and sends nothing.
 * Cancelled once Pay was pressed, the payment still lands and its receipt
 * still opens, since the money is taken either way.
 */
function PayDialog({
  patron,
  ledger,
  onPaid,
  onClose,
}: {
  patron: PatronOut;
  ledger: PatronFeesOut;
  onPaid: (receipt: ReceiptOut) => void;
  onClose: () => void;
}) {
  const { t, locale } = useTranslation();
  const payment = usePayment(patron.id, onPaid);
  const exponent = feeExponent(ledger.currency_exponent) ?? 0;
  const [typed, setTyped] = useState(
    feeForInput(ledger.owed_minor, exponent, locale),
  );
  const [method, setMethod] = useState<PaymentMethod>(PaymentMethod.cash);
  const [invalid, setInvalid] = useState(false);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const minor = positiveFee(typed, exponent, locale);
    setInvalid(minor === undefined);
    if (minor !== undefined) payment.pay(minor, method);
  };

  return (
    <Modal
      title={t("patronFees.payTitle", { name: patronFullName(patron) })}
      onClose={onClose}
    >
      <form onSubmit={submit} className="space-y-3">
        <label className="block text-sm">
          <span className="block mb-1">
            {t("patronFees.amount", { currency: ledger.currency ?? "" })}
          </span>
          <input
            className={FIELD}
            inputMode="decimal"
            autoComplete="off"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
          />
        </label>
        <label className="block text-sm">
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
        {invalid && (
          <p
            role="alert"
            className="text-xs text-danger-600 dark:text-danger-300"
          >
            {t("patronFees.badAmount")}
          </p>
        )}
        {payment.error != null && (
          <ErrorState
            error={wordedRefusal(payment.error, t)}
            fallback={t("patronFees.couldNotPay")}
          />
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" disabled={payment.isPaying}>
            {payment.isPaying ? t("patronFees.paying") : t("patronFees.pay")}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/**
 * Give back money paid on a found copy's replacement: the amount, offered as
 * all that is due back, and the method.
 *
 * **Keyed as `PayDialog` is** (`useRefund`), so a double click or a retry is
 * one refund. An amount above what is due back is refused here and sends
 * nothing; the server refuses it too.
 */
function RefundDialog({
  patron,
  ledger,
  fee,
  onClose,
}: {
  patron: PatronOut;
  ledger: PatronFeesOut;
  fee: FeeOut;
  onClose: () => void;
}) {
  const { t, locale } = useTranslation();
  const refund = useRefund(patron.id, onClose);
  const exponent = feeExponent(ledger.currency_exponent) ?? 0;
  const due = fee.refund_due_minor ?? 0;
  const [typed, setTyped] = useState(feeForInput(due, exponent, locale));
  const [method, setMethod] = useState<PaymentMethod>(PaymentMethod.cash);
  const [problem, setProblem] = useState<"bad" | "over" | null>(null);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const minor = positiveFee(typed, exponent, locale);
    const found = refundProblem(minor, due);
    setProblem(found);
    if (found === null && minor !== undefined)
      refund.give(fee.id, minor, method);
  };

  return (
    <Modal
      title={t("patronFees.refundTitle", { name: patronFullName(patron) })}
      onClose={onClose}
    >
      <form onSubmit={submit} className="space-y-3">
        <p className="text-sm">{feeTitle(fee, t)}</p>
        <label className="block text-sm">
          <span className="block mb-1">
            {t("patronFees.amount", { currency: fee.currency })}
          </span>
          <input
            className={FIELD}
            inputMode="decimal"
            autoComplete="off"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
          />
        </label>
        <label className="block text-sm">
          <span className="block mb-1">{t("patronFees.refundedAs")}</span>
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
        <RefundProblem problem={problem} />
        {refund.error != null && (
          <ErrorState
            error={refundRefusal(refund.error, t)}
            fallback={t("patronFees.couldNotRefund")}
          />
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" disabled={refund.isGiving}>
            {refund.isGiving
              ? t("patronFees.refunding")
              : t("patronFees.giveRefund")}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/** Why a typed refund was not sent, worded, or nothing when it was. */
function RefundProblem({ problem }: { problem: "bad" | "over" | null }) {
  const { t } = useTranslation();
  if (problem === null) return null;
  return (
    <p role="alert" className="text-xs text-danger-600 dark:text-danger-300">
      {t(
        problem === "bad"
          ? "patronFees.badAmount"
          : "patronFees.refused.overRefund",
      )}
    </p>
  );
}

/** What stops a typed refund being sent: not an amount, more than is due back, or nothing. */
function refundProblem(
  minor: number | undefined,
  due: number,
): "bad" | "over" | null {
  if (minor === undefined) return "bad";
  return minor > due ? "over" : null;
}

/**
 * A judgement with its reason: waive, charge by hand, void. The reason is
 * required, as the server and the ledger's CHECK require it; an amount, where
 * the judgement takes one, is checked here before anything is sent.
 */
function ReasonDialog({
  title,
  explain,
  amount,
  submitLabel,
  judgements,
  onSubmit,
  onClose,
}: {
  title: string;
  explain?: string;
  amount?: { label: string; required: boolean; exponent: number };
  submitLabel: string;
  judgements: UseFeeJudgementsResult;
  onSubmit: (amount: number | undefined, reason: string) => void;
  onClose: () => void;
}) {
  const { t, locale } = useTranslation();
  const [typed, setTyped] = useState("");
  const [reason, setReason] = useState("");
  const [invalid, setInvalid] = useState(false);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const parsed = amountOf(typed, amount, locale);
    setInvalid(parsed === "invalid");
    if (parsed !== "invalid" && !judgements.isBusy) {
      onSubmit(parsed, reason.trim());
    }
  };

  return (
    <Modal title={title} onClose={onClose}>
      <form onSubmit={submit} className="space-y-3">
        {explain !== undefined && <p className="text-sm">{explain}</p>}
        {amount !== undefined && (
          <label className="block text-sm">
            <span className="block mb-1">{amount.label}</span>
            <input
              className={FIELD}
              inputMode="decimal"
              autoComplete="off"
              value={typed}
              onChange={(event) => setTyped(event.target.value)}
            />
          </label>
        )}
        <label className="block text-sm">
          <span className="block mb-1">{t("patronFees.reason")}</span>
          <input
            className={FIELD}
            autoComplete="off"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
        <ReasonFooter
          invalid={invalid}
          blank={reason.trim() === ""}
          submitLabel={submitLabel}
          judgements={judgements}
          onClose={onClose}
        />
      </form>
    </Modal>
  );
}

/** A reason dialog's alerts and its buttons, below the fields. */
function ReasonFooter({
  invalid,
  blank,
  submitLabel,
  judgements,
  onClose,
}: {
  invalid: boolean;
  blank: boolean;
  submitLabel: string;
  judgements: UseFeeJudgementsResult;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  return (
    <>
      {invalid && (
        <p
          role="alert"
          className="text-xs text-danger-600 dark:text-danger-300"
        >
          {t("patronFees.badAmount")}
        </p>
      )}
      {judgements.error != null && (
        <ErrorState
          error={wordedRefusal(judgements.error, t)}
          fallback={t("patronFees.couldNotSave")}
        />
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="secondary" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" disabled={blank || judgements.isBusy}>
          {judgements.isBusy ? t("patronFees.saving") : submitLabel}
        </Button>
      </div>
    </>
  );
}

/**
 * The typed amount: minor units, `undefined` where none was asked for or an
 * optional one was left empty, `"invalid"` where what was typed cannot be sent.
 */
function amountOf(
  typed: string,
  amount: { required: boolean; exponent: number } | undefined,
  locale: Locale,
): number | undefined | "invalid" {
  if (amount === undefined) return undefined;
  if (typed.trim() === "" && !amount.required) return undefined;
  return positiveFee(typed, amount.exponent, locale) ?? "invalid";
}

/**
 * A typed amount the desk may send: positive minor units in the locale's own
 * separator (`parseFee`), else `undefined`. The server refuses a nought, so an
 * empty box or a zero is refused here as what cannot be sent.
 */
function positiveFee(
  typed: string,
  exponent: number,
  locale: Locale,
): number | undefined {
  const minor = parseFee(typed, exponent, locale);
  return typeof minor === "number" && minor > 0 ? minor : undefined;
}

/** A small action in the box's own row of text buttons. */
function LinkButton({
  label,
  onClick,
  disabled = false,
  danger = false,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={`text-xs hover:underline disabled:opacity-40 ${
        danger
          ? "text-danger-600 dark:text-danger-300"
          : "text-paper-600 dark:text-paper-400"
      }`}
    >
      {label}
    </button>
  );
}
