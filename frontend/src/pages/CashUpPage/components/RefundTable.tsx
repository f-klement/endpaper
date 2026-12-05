import type { StatisticsRefundLineOut } from "../../../api/generated/model";
import { useTranslation } from "../../../i18n";
import { clockTime, numericDate } from "../../../lib/date";
import { METHOD_NAMES, TILL_NAMES, type Money } from "../types";

/**
 * One list of the day's refunds, by number, time, method and till: money that
 * left the drawer. A refund given that day and voided since says when it was
 * voided, which is the day the void counts on.
 */
export default function RefundTable({
  title,
  lines,
  money,
}: {
  title: string;
  lines: StatisticsRefundLineOut[];
  money: Money;
}) {
  const { t, locale } = useTranslation();
  return (
    <section className="flex flex-col gap-1 text-sm">
      <h2 className="font-medium">{title}</h2>
      {lines.length === 0 ? (
        <p className="text-paper-600 dark:text-paper-400">{t("cashUp.none")}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left">
            <thead>
              <tr>
                <th className="px-2">{t("cashUp.receipt")}</th>
                <th className="px-2">{t("cashUp.givenAt")}</th>
                <th className="px-2">{t("cashUp.givenAs")}</th>
                <th className="px-2">{t("cashUp.till")}</th>
                <th className="px-2 text-right">{t("cashUp.total")}</th>
                <th className="px-2">{t("cashUp.voidedAt")}</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((line) => (
                <tr key={line.refund}>
                  <td className="px-2 tabular-nums">{line.refund}</td>
                  <td className="px-2 tabular-nums">
                    {numericDate(line.given_at, locale)}{" "}
                    {clockTime(line.given_at, locale)}
                  </td>
                  <td className="px-2">{t(METHOD_NAMES[line.method])}</td>
                  <td className="px-2">{t(TILL_NAMES[line.till])}</td>
                  <td className="px-2 text-right tabular-nums">
                    {money(line.amount_minor)}
                  </td>
                  <td className="px-2 tabular-nums">
                    {line.voided_at
                      ? `${numericDate(line.voided_at, locale)} ${clockTime(line.voided_at, locale)}`
                      : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
