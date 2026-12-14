import type { AccruedFeeOut } from "../../../api/generated/model";
import { Button, errorText } from "../../../components";
import { useTranslation } from "../../../i18n";
import { hourMinute } from "../../../lib/date";
import { ChargedFee, RecordScanFeedback } from "../../components";
import { useDeskPayment, type UseDeskHoldResult } from "../hooks";

/**
 * The desk holding a patron by a hold code off their record (ticket 825
 * phase 9, Q137): each copy scanned is returned or lent for that patron, as
 * the record's own desk does, and nothing on screen names them, since a
 * station faces the queue. `mayOverride` is an admin's own session, never a
 * station's (Q106). A return's fee pops up as on the record where the server
 * sent one, which it does to a member's phone alone (Q348).
 */
export default function HeldPatron({
  holding,
  mayOverride,
}: {
  holding: UseDeskHoldResult;
  mayOverride: boolean;
}) {
  return (
    <>
      <HoldLine holding={holding} mayOverride={mayOverride} />
      {holding.fee !== null && (
        <HeldFee
          key={holding.fee.fee_id}
          fee={holding.fee}
          onClose={holding.dismissFee}
        />
      )}
    </>
  );
}

/** The hold, and the last scan under it; or why there is none. */
function HoldLine({
  holding,
  mayOverride,
}: {
  holding: UseDeskHoldResult;
  mayOverride: boolean;
}) {
  const { t, locale } = useTranslation();
  if (holding.until === null) {
    if (holding.ended) return <p role="alert">{t("desk.hold.ended")}</p>;
    if (holding.error == null) return null;
    return <p role="alert">{t("desk.hold.refused")}</p>;
  }
  const until = new Date(holding.until).toISOString();
  return (
    <section className="space-y-2">
      <p className="flex items-center gap-2 text-sm">
        <span role="status">
          {t("desk.hold.holding", { time: hourMinute(until, locale) })}
        </span>
        <Button size="sm" variant="secondary" onClick={holding.letGo}>
          {t("desk.hold.letGo")}
        </Button>
      </p>
      <RecordScanFeedback desk={holding} mayOverride={mayOverride} />
    </section>
  );
}

/**
 * The record's fee popup (`ChargedFee`, Q348) for the patron held, its
 * payment's key made as it opens (`useDeskPayment`), and a refusal worded as
 * the desk's own payment panel words one.
 */
function HeldFee({
  fee,
  onClose,
}: {
  fee: AccruedFeeOut;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const payment = useDeskPayment(fee.patron_id, onClose);
  const error =
    payment.error == null
      ? null
      : errorText(payment.error, t("desk.fees.failed"), t);
  return (
    <ChargedFee fee={fee} payment={{ ...payment, error }} onClose={onClose} />
  );
}
