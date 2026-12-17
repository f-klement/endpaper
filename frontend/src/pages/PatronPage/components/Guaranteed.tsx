import type {
  Locale,
  PatronGuaranteedListOut,
  PatronGuaranteedOut,
} from "../../../api/generated/model";
import { useTranslation } from "../../../i18n";
import { feeExponent, formatFee } from "../../../lib/money";
import { usePatronOwnGuaranteed } from "../hooks";
import { feeWhat } from "./MyFees";
import { DueLine } from "./MyLoans";

const HEADING =
  "text-sm font-semibold uppercase tracking-wide text-paper-600 dark:text-paper-400";
const QUIET = "text-sm text-paper-600 dark:text-paper-400";

/**
 * Those the signed in patron answers for (ticket 885, owner Q403): each one's
 * first name, open loans and open fees, and nothing else of them, which is all
 * the server sends. Paid at the desk, so nothing here writes. Drawn by nothing
 * for a patron who answers for nobody, and nothing while it loads or when it
 * fails: most patrons answer for nobody, and a spinner or an error box on
 * every home card would speak of a panel they never have.
 */
export default function Guaranteed({ signedIn }: { signedIn: boolean }) {
  const { t, locale } = useTranslation();
  const { guaranteed } = usePatronOwnGuaranteed(signedIn);

  if (guaranteed === undefined || guaranteed.guaranteed.length === 0)
    return null;
  return (
    <section className="space-y-3">
      <h3 className={HEADING}>{t("patronGuaranteed.title")}</h3>
      <ul className="space-y-4">
        {keyedByName(guaranteed.guaranteed).map(({ key, child }) => (
          <Child key={key} child={child} money={moneyOf(guaranteed, locale)} />
        ))}
      </ul>
    </section>
  );
}

/**
 * Each child with a key built from its name. The server sends no patron id
 * (`PatronGuaranteedOut`), so two children of one name are told apart by
 * which of them it is, in the server's order: the key stays with the child
 * when a sibling of another name joins or leaves the list, which a key on
 * the list's position would not.
 */
function keyedByName(
  children: PatronGuaranteedOut[],
): { key: string; child: PatronGuaranteedOut }[] {
  const seen = new Map<string, number>();
  return children.map((child) => {
    const nth = (seen.get(child.name) ?? 0) + 1;
    seen.set(child.name, nth);
    return { key: `${child.name}#${String(nth)}`, child };
  });
}

type Money = (minor: number, currency: string) => string;

function moneyOf(answer: PatronGuaranteedListOut, locale: Locale): Money {
  const exponent = feeExponent(answer.currency_exponent);
  return (minor, currency) =>
    formatFee(
      minor,
      currency,
      currency === answer.currency ? exponent : null,
      locale,
    );
}

function Child({ child, money }: { child: PatronGuaranteedOut; money: Money }) {
  const { t } = useTranslation();
  const currency = child.fees[0]?.currency;
  return (
    <li className="space-y-2">
      <p className="text-sm font-semibold text-paper-900 dark:text-paper-100">
        {child.name}
      </p>
      {child.loans.length === 0 && child.fees.length === 0 && (
        <p className={QUIET}>{t("patronGuaranteed.nothing")}</p>
      )}
      <ul className="space-y-2">
        {child.loans.map((loan) => (
          <li key={loan.id}>
            <p className="text-sm text-paper-900 dark:text-paper-100">
              {loan.title ?? t("patron.loans.removed")}
            </p>
            <DueLine loan={loan} />
          </li>
        ))}
        {child.fees.map((fee) => (
          <li key={fee.id} className={QUIET}>
            {t("patronGuaranteed.fee", {
              what: feeWhat(fee, t),
              amount: money(fee.owed_minor, fee.currency),
            })}
          </li>
        ))}
      </ul>
      {currency !== undefined && (
        <p className="text-sm font-semibold text-paper-900 dark:text-paper-100">
          {t("patronFees.owed", { amount: money(child.owed_minor, currency) })}
        </p>
      )}
    </li>
  );
}
