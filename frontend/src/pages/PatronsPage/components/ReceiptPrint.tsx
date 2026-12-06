import type {
  FeeLoanOut,
  FeeOut,
  Locale,
  ReceiptLineOut,
  ReceiptOut,
} from "../../../api/generated/model";
import { Button, Modal } from "../../../components";
import { useTranslation, type Translate } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import { loanState } from "../../../lib/loanState";
import { formatFee } from "../../../lib/money";
import { useLibraryName } from "../hooks";
import { feeTitle, methodKey } from "../types";

interface ReceiptPrintProps {
  receipt: ReceiptOut;
  /** The library currency's exponent, where the receipt is in that currency. */
  exponent: number | null;
  onClose: () => void;
}

/**
 * One receipt, to read and to print: the library's name, the receipt number,
 * when and by whom, the patron, each fee it paid, the total and the method.
 *
 * **What prints is the receipt and nothing else**: `data-print-alone` is what
 * the print rule in `index.css` keeps, so the patron record behind the dialog,
 * with the address and the loans on it, never reaches the paper. A print view
 * rather than a PDF, because a receipt printer prints a page.
 *
 * **A name or a card the server left out is left out here**: a station's
 * receipt and an anonymised one carry neither, and the line goes rather than
 * printing an empty card number.
 *
 * **A void prints its date and names nobody**: who voided it is the library's
 * record, not the patron's paper, and the design's receipt names only who
 * took the money.
 */
export default function ReceiptPrint({
  receipt,
  exponent,
  onClose,
}: ReceiptPrintProps) {
  const { t, locale } = useTranslation();
  const libraryName = useLibraryName();
  const money = (minor: number) =>
    formatFee(minor, receipt.currency, exponent, locale);

  return (
    <Modal title={t("patronReceipt.dialogTitle")} onClose={onClose}>
      <div
        data-print-alone
        className="rounded-xl border border-paper-300 p-4 text-sm text-paper-900 dark:border-paper-600 dark:text-paper-100"
      >
        {libraryName !== "" && (
          <p className="text-base font-semibold">{libraryName}</p>
        )}
        <h3 className="font-semibold">
          {t("patronReceipt.number", { id: receipt.id })}
        </h3>
        <p className="text-xs">
          {t("patronReceipt.taken", {
            date: numericDate(receipt.taken_at, locale),
            user: receipt.taken_by,
          })}
        </p>
        {receipt.patron_name != null && receipt.card_number != null && (
          <p className="mt-1">
            {t("patronReceipt.patron", {
              name: receipt.patron_name,
              card: receipt.card_number,
            })}
          </p>
        )}
        <ul className="mt-3 space-y-2">
          {receipt.lines.map((line) => (
            <ReceiptLine key={line.fee_id} line={line} money={money} />
          ))}
        </ul>
        <p className="mt-3 flex justify-between font-semibold">
          <span>{t("patronReceipt.total")}</span>
          <span>{money(receipt.total_minor)}</span>
        </p>
        <p className="text-xs">
          {t("patronReceipt.method", { method: t(methodKey(receipt.method)) })}
        </p>
        {receipt.voided_at != null && (
          <p className="mt-2 text-xs font-medium text-danger-600 dark:text-danger-300">
            {t("patronReceipt.voided", {
              date: numericDate(receipt.voided_at, locale),
            })}
          </p>
        )}
      </div>
      <Button size="sm" onClick={() => window.print()}>
        {t("patronReceipt.print")}
      </Button>
    </Modal>
  );
}

/** One fee the receipt paid: what it was for, its dates and days, the part paid. */
function ReceiptLine({
  line,
  money,
}: {
  line: ReceiptLineOut;
  money: (minor: number) => string;
}) {
  const { t } = useTranslation();
  return (
    <li>
      <p className="flex justify-between gap-2">
        <span>{feeTitle(line.fee, t, "patronReceipt.withheldTitle")}</span>
        <span>{money(line.amount_minor)}</span>
      </p>
      <FeeDetail fee={line.fee} />
    </li>
  );
}

/** A late fee's dates and days; nothing for a charge made by hand. */
function FeeDetail({ fee }: { fee: FeeOut }) {
  const { t, locale } = useTranslation();
  const loan = fee.loan;
  if (fee.late_days == null || fee.charged_days == null) return null;
  const ended = loan ? endedText(loan, locale, t) : null;
  const dates = [
    loan?.due_at != null &&
      t("patronReceipt.due", { date: numericDate(loan.due_at, locale) }),
    ended,
    t("patronFees.days", { late: fee.late_days, charged: fee.charged_days }),
  ].filter(Boolean);
  return <p className="text-xs">{dates.join(", ")}</p>;
}

/**
 * When the loan ended, or null while it is out: lost where it was declared
 * lost, since that closes it with a return stamp at the same instant (ticket 844).
 */
function endedText(
  loan: FeeLoanOut,
  locale: Locale,
  t: Translate,
): string | null {
  const { returnedOn, lostOn } = loanState(loan);
  if (lostOn !== null)
    return t("patronReceipt.lost", { date: numericDate(lostOn, locale) });
  if (returnedOn === null) return null;
  return t("patronReceipt.returned", { date: numericDate(returnedOn, locale) });
}
