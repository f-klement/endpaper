import type { StatisticsTillTotalOut } from "../../../api/generated/model";
import { useTranslation } from "../../../i18n";
import { METHOD_NAMES, TILL_NAMES, type Money } from "../types";

/**
 * What each till took by each method that day, what was voided there, what
 * left it by refund net of the refunds voided, and the difference, which is
 * what the drawer should hold beyond its float.
 */
export default function TillTotals({
  totals,
  money,
}: {
  totals: StatisticsTillTotalOut[];
  money: Money;
}) {
  const { t } = useTranslation();
  return (
    <section className="flex flex-col gap-1 text-sm">
      <h2 className="font-medium">{t("cashUp.totals")}</h2>
      {totals.length === 0 ? (
        <p className="text-paper-600 dark:text-paper-400">{t("cashUp.none")}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left">
            <thead>
              <tr>
                <th className="px-2">{t("cashUp.till")}</th>
                <th className="px-2">{t("cashUp.method")}</th>
                <th className="px-2 text-right">{t("cashUp.takenTotal")}</th>
                <th className="px-2 text-right">{t("cashUp.voidedTotal")}</th>
                <th className="px-2 text-right">{t("cashUp.refundedTotal")}</th>
                <th className="px-2 text-right">{t("cashUp.net")}</th>
              </tr>
            </thead>
            <tbody>
              {totals.map((total) => (
                <tr key={`${total.till}-${total.method}`}>
                  <td className="px-2">{t(TILL_NAMES[total.till])}</td>
                  <td className="px-2">{t(METHOD_NAMES[total.method])}</td>
                  <td className="px-2 text-right tabular-nums">
                    {money(total.taken_minor)}
                  </td>
                  <td className="px-2 text-right tabular-nums">
                    {money(total.voided_minor)}
                  </td>
                  <td className="px-2 text-right tabular-nums">
                    {money(total.refunded_minor)}
                  </td>
                  <td className="px-2 text-right tabular-nums">
                    {money(
                      total.taken_minor -
                        total.voided_minor -
                        total.refunded_minor,
                    )}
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
