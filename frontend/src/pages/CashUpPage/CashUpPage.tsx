import { useState } from "react";
import { Link } from "react-router-dom";

import type { StatisticsCashUpOut } from "../../api/generated/model";
import { Button, ErrorState, Spinner } from "../../components";
import { useTranslation } from "../../i18n";
import { feeExponent, formatFee } from "../../lib/money";
import { Page, PageHeader } from "../components";
import ReceiptTable from "./components/ReceiptTable";
import RefundTable from "./components/RefundTable";
import TillTotals from "./components/TillTotals";
import { useCashUp } from "./hooks";

/**
 * One day's cash up, for an admin in library mode: the receipts taken and
 * voided that day, the refunds given and voided that day, and what each till
 * took and gave back by method, to count the drawer against and to print.
 *
 * **A void is on the day it was made**, whenever its receipt was taken, as the
 * money tab counts it; a refund on the day given, its void on the day voided. The server names no patron and no member, and this
 * page draws what it is sent.
 */
export default function CashUpPage() {
  const { t } = useTranslation();
  const [day, setDay] = useState("");
  const { cashUp, isLoading, error, refetch } = useCashUp(day);
  return (
    <Page>
      <PageHeader
        icon="chart"
        title={t("cashUp.title")}
        actions={
          <Button size="sm" onClick={() => window.print()}>
            {t("cashUp.print")}
          </Button>
        }
      />
      <div className="flex flex-wrap items-center gap-3 text-sm text-paper-700 dark:text-paper-300 print:hidden">
        <Link to="/statistics" className="text-accent-600 dark:text-accent-400">
          {t("cashUp.back")}
        </Link>
        <label className="flex items-center gap-2">
          {t("cashUp.day")}
          <input
            type="date"
            className="field w-auto"
            value={day || (cashUp?.day ?? "")}
            onChange={(event) => setDay(event.target.value)}
          />
        </label>
      </div>
      <Body
        cashUp={cashUp}
        isLoading={isLoading}
        error={error}
        refetch={refetch}
      />
    </Page>
  );
}

function Body({
  cashUp,
  isLoading,
  error,
  refetch,
}: ReturnType<typeof useCashUp>) {
  const { t } = useTranslation();
  if (isLoading) return <Spinner label={t("cashUp.loading")} />;
  if (error || !cashUp) {
    return (
      <ErrorState
        error={error}
        fallback={t("cashUp.couldNotLoad")}
        onRetry={refetch}
      />
    );
  }
  return <Sheet cashUp={cashUp} />;
}

/** The day's tables, every sum in the cash up's own currency. */
function Sheet({ cashUp }: { cashUp: StatisticsCashUpOut }) {
  const { t, locale } = useTranslation();
  const { currency } = cashUp;
  if (!currency) {
    return (
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("cashUp.noCurrency")}
      </p>
    );
  }
  const exponent = feeExponent(cashUp.currency_exponent);
  const money = (minor: number) => formatFee(minor, currency, exponent, locale);
  return (
    <>
      <TillTotals totals={cashUp.totals} money={money} />
      <ReceiptTable
        title={t("cashUp.taken")}
        lines={cashUp.taken}
        money={money}
      />
      <ReceiptTable
        title={t("cashUp.voided")}
        lines={cashUp.voided}
        money={money}
      />
      <RefundTable
        title={t("cashUp.refunded")}
        lines={cashUp.refunded}
        money={money}
      />
      <RefundTable
        title={t("cashUp.refundsVoided")}
        lines={cashUp.refunds_voided}
        money={money}
      />
    </>
  );
}
