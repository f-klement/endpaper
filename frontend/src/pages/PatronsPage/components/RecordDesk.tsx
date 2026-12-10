import { useState, type FormEvent } from "react";

import {
  type AccruedFeeOut,
  PaymentMethod,
  type RecordScanIn,
  type RecordScanOutOutcome,
} from "../../../api/generated/model";
import { ApiError } from "../../../api/mutator";
import { Button, ErrorState, Modal, errorText } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { formatFee } from "../../../lib/money";
import { DeskCopyList, HeldFor } from "../../components";
import {
  useCollectFee,
  useRecordDesk,
  type UseRecordDeskResult,
} from "../hooks";
import { PAYMENT_METHODS, methodKey, wordedRefusal } from "../types";

const HEADING = "text-xs font-medium text-paper-700 dark:text-paper-300";
const FIELD =
  "w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700";

/** The refusals the record's desk words itself, by the `code` the server sent. */
const REFUSALS: Readonly<Record<string, MessageKey>> = {
  loan_limit: "desk.refused.loanLimit",
  card_withdrawn: "desk.refused.cardWithdrawn",
  no_loan_period: "desk.refused.noLoanPeriod",
  not_lendable: "desk.refused.notLendable",
  digital_copy: "desk.refused.digitalCopy",
  restricted: "desk.refused.restricted",
  loan_already_requested: "desk.refused.alreadyRequested",
  fees_due: "desk.refused.feesDue",
  held_for_another: "desk.refused.heldForAnother",
  lent_to_another: "recordDesk.refused.lentToAnother",
  lost: "recordDesk.refused.lost",
};

/** The refusals with no `code`, by status. */
const BY_STATUS: Readonly<Record<number, MessageKey>> = {
  400: "desk.refused.unreadable",
  404: "desk.refused.notFound",
};

/** The sentence for each answer the record's desk shows; a switch shows none. */
const ANSWER_TEXT: Record<
  Exclude<RecordScanOutOutcome, "switch">,
  MessageKey
> = {
  returned: "recordDesk.returned",
  held: "desk.held",
  lent: "recordDesk.lent",
  requested: "desk.requested",
  choose: "desk.choose",
};

/** The acknowledgement a refusal is passed with, one flag per refusal as the server keeps them. */
type Acknowledgement = keyof Pick<
  RecordScanIn,
  | "acknowledge_not_lendable"
  | "acknowledge_fees_due"
  | "acknowledge_limit"
  | "acknowledge_held_for_another"
>;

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
 * starts a fresh desk.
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
      <Refusal desk={desk} isAdmin={isAdmin} />
      <Answer desk={desk} />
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
 * The last answer and its copies, with a pick where the scan named several. A
 * held copy names its reader with Ready beside it (`HeldFor`), as at the desk.
 */
function Answer({ desk }: { desk: UseRecordDeskResult }) {
  const { t } = useTranslation();
  const result = desk.result;
  if (result === null || result.outcome === "switch") return null;
  const choosing = result.outcome === "choose";
  return (
    <div className="space-y-2">
      {result.held ? (
        <HeldFor key={result.held.pickup_id} held={result.held} />
      ) : (
        <p role="status">{t(ANSWER_TEXT[result.outcome])}</p>
      )}
      {result.pickup_cancelled === true && (
        <p>{t("recordDesk.pickupCancelled")}</p>
      )}
      <DeskCopyList
        copies={result.copies}
        onPick={
          choosing ? (bookId) => desk.scan({ book_id: bookId }) : undefined
        }
      />
    </div>
  );
}

/**
 * The last scan's refusal, with the way past it where there is one: the scan
 * sent again with that one acknowledgement added to those it carried, so
 * passing one refusal never passes another.
 */
function Refusal({
  desk,
  isAdmin,
}: {
  desk: UseRecordDeskResult;
  isAdmin: boolean;
}) {
  const { t } = useTranslation();
  if (desk.error == null) return null;
  const refusal = refusalOf(desk.error);
  const way = wayPast(refusal, isAdmin);
  const last = desk.last;
  return (
    <div role="alert" className="space-y-2">
      <p>{refusal ? t(refusal) : errorText(desk.error, t("desk.failed"), t)}</p>
      {way !== null && "ask" in way && <p>{t(way.ask)}</p>}
      {way !== null && "flag" in way && last !== null && (
        <Button
          size="sm"
          onClick={() => desk.scan({ ...last, [way.flag]: true })}
        >
          {t(
            way.flag === "acknowledge_held_for_another"
              ? "recordDesk.lendAndCancel"
              : "desk.lendAnyway",
          )}
        </Button>
      )}
    </div>
  );
}

type WayPast = { flag: Acknowledgement } | { ask: MessageKey } | null;

/**
 * The acknowledgement that passes this refusal, or the sentence sending a
 * member to an admin where only an admin's would. Past the loan limit and
 * past another reader's pickup are an admin's alone (Q106); the server
 * refuses either flag from a member whatever this offers.
 */
function wayPast(refusal: MessageKey | null, isAdmin: boolean): WayPast {
  switch (refusal) {
    case "desk.refused.notLendable":
      return { flag: "acknowledge_not_lendable" };
    case "desk.refused.feesDue":
      return { flag: "acknowledge_fees_due" };
    case "desk.refused.loanLimit":
      return isAdmin
        ? { flag: "acknowledge_limit" }
        : { ask: "desk.askAnAdmin" };
    case "desk.refused.heldForAnother":
      return isAdmin
        ? { flag: "acknowledge_held_for_another" }
        : { ask: "recordDesk.askAnAdminHeld" };
    default:
      return null;
  }
}

/** The message key for a refusal the record's desk words itself, or null. */
function refusalOf(error: unknown): MessageKey | null {
  if (!(error instanceof ApiError)) return null;
  const key =
    error.code === undefined
      ? BY_STATUS[error.status]
      : Object.hasOwn(REFUSALS, error.code)
        ? REFUSALS[error.code]
        : undefined;
  return key ?? null;
}

/**
 * The fee a return just charged (Q136): its amount, what is owed in all now,
 * and either Collected now, one payment of that amount to that fee alone by
 * the method chosen (cash first, as the Pay dialog offers it, Q321), or Leave
 * open, which sends nothing and leaves the fee on the patron's ledger.
 *
 * **The payment's key is made as this popup opens** (`useCollectFee`), so a
 * double click is one receipt, and the next fee's popup gets its own key.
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
  const { t, locale } = useTranslation();
  const collect = useCollectFee(patronId, onClose);
  const [method, setMethod] = useState<PaymentMethod>(PaymentMethod.cash);
  const money = (minor: number) => formatFee(minor, fee.currency, null, locale);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    collect.pay(fee.amount_minor, method, [fee.fee_id]);
  };

  return (
    <Modal title={t("recordDesk.fee.title")} onClose={onClose}>
      <form onSubmit={submit} className="space-y-3 text-sm">
        <p>
          {t("recordDesk.fee.charged", {
            amount: money(fee.amount_minor),
            owed: money(fee.owed_minor),
          })}
        </p>
        <label className="block">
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
        {collect.error != null && (
          <ErrorState
            error={wordedRefusal(collect.error, t)}
            fallback={t("patronFees.couldNotPay")}
          />
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t("recordDesk.fee.leaveOpen")}
          </Button>
          <Button type="submit" disabled={collect.isPaying}>
            {collect.isPaying
              ? t("patronFees.paying")
              : t("recordDesk.fee.collected")}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
