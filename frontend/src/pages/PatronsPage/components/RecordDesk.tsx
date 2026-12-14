import { useState, type FormEvent } from "react";

import type { AccruedFeeOut } from "../../../api/generated/model";
import { Button, Modal, QrCode, errorText } from "../../../components";
import { useTranslation } from "../../../i18n";
import { hourMinute } from "../../../lib/date";
import { ChargedFee, RecordScanFeedback } from "../../components";
import { useCollectFee, usePhoneHandOff, useRecordDesk } from "../hooks";
import { wordedRefusal } from "../types";

const HEADING = "text-xs font-medium text-paper-700 dark:text-paper-300";
const FIELD =
  "w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700";

interface RecordDeskProps {
  patronId: number;
  /** An admin alone passes a loan limit or lends a copy held for another (Q106). */
  isAdmin: boolean;
  /** Another card was scanned: open its holder's record. */
  onSwitch: (patronId: number) => void;
}

/**
 * The desk on one patron's record (ticket 825 phase 8): a copy of theirs
 * scanned is returned, a copy on the shelf is lent to them, and another
 * card opens that card's record. **A return is never refused for a fee**
 * (Q136): it is done before the fee popup opens, and the popup only asks
 * whether the money is taken now. The caller keys it by patron, so a switch
 * starts a fresh desk. Scan with a phone hands the patron to a phone or
 * station by a hold code (phase 9, Q137).
 */
export default function RecordDesk({
  patronId,
  isAdmin,
  onSwitch,
}: RecordDeskProps) {
  const { t } = useTranslation();
  const desk = useRecordDesk(patronId, onSwitch);
  const [code, setCode] = useState("");

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const scanned = code.trim();
    if (scanned === "" || desk.isScanning) return;
    setCode("");
    desk.scan({ scanned });
  };

  return (
    <section className="space-y-2">
      <h3 className={HEADING}>{t("recordDesk.title")}</h3>
      <form onSubmit={submit}>
        <label className="block text-sm">
          <span className="block mb-1">{t("recordDesk.scan")}</span>
          <input
            className={FIELD}
            value={code}
            onChange={(event) => setCode(event.target.value)}
            autoComplete="off"
            autoFocus
          />
        </label>
      </form>
      <PhoneHandOff patronId={patronId} />
      <RecordScanFeedback desk={desk} mayOverride={isAdmin} />
      {desk.fee !== null && (
        <FeePopup
          key={desk.fee.fee_id}
          patronId={patronId}
          fee={desk.fee}
          onClose={desk.dismissFee}
        />
      )}
    </section>
  );
}

/**
 * Scan with a phone (Q137): a new hold code each time it opens, shown as a QR
 * code and in text, for a phone or station at the desk to read. It works
 * once, within ten minutes; the hold it gives lasts until ten idle minutes
 * (Q347), which the reading device shows.
 */
function PhoneHandOff({ patronId }: { patronId: number }) {
  const { t, locale } = useTranslation();
  const handOff = usePhoneHandOff(patronId);
  const [open, setOpen] = useState(false);
  const shown = handOff.code;
  return (
    <>
      <Button
        type="button"
        size="sm"
        variant="secondary"
        onClick={() => {
          setOpen(true);
          handOff.mint();
        }}
      >
        {t("recordDesk.phone.open")}
      </Button>
      {open && (
        <Modal
          title={t("recordDesk.phone.title")}
          onClose={() => setOpen(false)}
        >
          <div className="space-y-3 text-sm">
            {handOff.error != null && (
              <p role="alert">
                {errorText(handOff.error, t("recordDesk.phone.failed"), t)}
              </p>
            )}
            {shown !== null && !handOff.isMinting && (
              <>
                <QrCode value={shown.code} label={t("recordDesk.phone.qr")} />
                <p className="font-mono break-all">{shown.code}</p>
                <p>
                  {t("recordDesk.phone.worksOnce", {
                    time: hourMinute(shown.expires_at, locale),
                  })}
                </p>
              </>
            )}
          </div>
        </Modal>
      )}
    </>
  );
}

/**
 * The record's fee popup (`ChargedFee`), with its payment's key made as it
 * opens (`useCollectFee`) and a refusal worded as the Pay dialog words it.
 */
function FeePopup({
  patronId,
  fee,
  onClose,
}: {
  patronId: number;
  fee: AccruedFeeOut;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const collect = useCollectFee(patronId, onClose);
  return (
    <ChargedFee
      fee={fee}
      payment={{ ...collect, error: wordedRefusal(collect.error, t) }}
      onClose={onClose}
    />
  );
}
