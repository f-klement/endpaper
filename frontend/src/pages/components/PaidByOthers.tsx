import type { PaidByAnotherOut } from "../../api/generated/model";
import { useTranslation } from "../../i18n";
import { numericDate } from "../../lib/date";
import { formatFee } from "../../lib/money";

/**
 * The payments other people brought to the desk for a patron (Q161), newest
 * first as the server sends them: the day, the amount, and the payer only
 * where they agreed to be named. On the patron's own card and on the staff
 * record alike; the caller draws the heading. Nothing while there are none.
 *
 * **Never which fees it settled nor who took it**: the server sends neither,
 * so the line tells the patron the desk was used for them and no more.
 */
export default function PaidByOthers({
  payments,
}: {
  payments: PaidByAnotherOut[];
}) {
  const { t, locale } = useTranslation();
  return (
    <ul className="space-y-1">
      {/* Keyed by what the row says, never its place. */}
      {payments.map((row) => {
        const words = {
          date: numericDate(row.paid_at, locale),
          amount: formatFee(
            row.amount_minor,
            row.currency,
            row.currency_exponent,
            locale,
          ),
        };
        return (
          <li
            key={`${row.paid_at}-${row.amount_minor}`}
            className="text-sm text-paper-700 dark:text-paper-300"
          >
            {row.payer_name == null
              ? t("paidByOthers.line", words)
              : t("paidByOthers.lineNamed", {
                  ...words,
                  payer: row.payer_name,
                })}
          </li>
        );
      })}
    </ul>
  );
}
