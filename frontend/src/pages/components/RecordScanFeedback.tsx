import type {
  RecordScanIn,
  RecordScanOut,
  RecordScanOutOutcome,
} from "../../api/generated/model";
import { ApiError } from "../../api/mutator";
import { Button, errorText } from "../../components";
import { useTranslation, type MessageKey } from "../../i18n";
import DeskCopyList from "./DeskCopyList";
import HeldFor from "./HeldFor";

/** The refusals a desk for one patron words itself, by the `code` the server sent. */
const REFUSALS: Readonly<Record<string, MessageKey>> = {
  loan_limit: "desk.refused.loanLimit",
  card_withdrawn: "desk.refused.cardWithdrawn",
  no_loan_period: "desk.refused.noLoanPeriod",
  not_lendable: "desk.refused.notLendable",
  damaged: "desk.refused.damaged",
  digital_copy: "desk.refused.digitalCopy",
  restricted: "desk.refused.restricted",
  loan_already_requested: "desk.refused.alreadyRequested",
  fees_due: "desk.refused.feesDue",
  patron_blocked: "desk.refused.patronBlocked",
  held_for_another: "desk.refused.heldForAnother",
  lent_to_another: "recordDesk.refused.lentToAnother",
  lost: "recordDesk.refused.lost",
};

/** The refusals with no `code`, by status. */
const BY_STATUS: Readonly<Record<number, MessageKey>> = {
  400: "desk.refused.unreadable",
  404: "desk.refused.notFound",
};

/** The sentence for each answer; a switch shows none. */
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
  | "acknowledge_damaged"
  | "acknowledge_fees_due"
  | "acknowledge_limit"
  | "acknowledge_held_for_another"
>;

/** What the feedback reads of a desk for one patron, and how it scans again. */
export interface PatronDesk {
  scan: (body: RecordScanIn) => void;
  last: RecordScanIn | null;
  result: RecordScanOut | null;
  error: unknown;
}

/**
 * The answer and refusal of a scan for one patron (ticket 825 phases 8 and
 * 9): on their record, and on a phone or station holding them by a hold
 * code, which answer alike. `mayOverride` is whether this session may pass a
 * loan limit or lend a copy held for another (Q106): an admin's own, never
 * a station's.
 */
export default function RecordScanFeedback({
  desk,
  mayOverride,
}: {
  desk: PatronDesk;
  mayOverride: boolean;
}) {
  return (
    <>
      <Refusal desk={desk} mayOverride={mayOverride} />
      <Answer desk={desk} />
    </>
  );
}

/**
 * The last answer and its copies, with a pick where the scan named several. A
 * held copy names its reader with Ready beside it (`HeldFor`), as at the desk.
 */
function Answer({ desk }: { desk: PatronDesk }) {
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
  mayOverride,
}: {
  desk: PatronDesk;
  mayOverride: boolean;
}) {
  const { t } = useTranslation();
  if (desk.error == null) return null;
  const refusal = refusalOf(desk.error);
  const way = wayPast(refusal, mayOverride);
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
 * past another reader's pickup are an admin's alone (Q106), and never at a
 * station; the server refuses either flag elsewhere whatever this offers.
 */
function wayPast(refusal: MessageKey | null, mayOverride: boolean): WayPast {
  switch (refusal) {
    case "desk.refused.notLendable":
      return { flag: "acknowledge_not_lendable" };
    case "desk.refused.damaged":
      return { flag: "acknowledge_damaged" };
    case "desk.refused.feesDue":
      return { flag: "acknowledge_fees_due" };
    case "desk.refused.loanLimit":
      return mayOverride
        ? { flag: "acknowledge_limit" }
        : { ask: "desk.askAnAdmin" };
    case "desk.refused.heldForAnother":
      return mayOverride
        ? { flag: "acknowledge_held_for_another" }
        : { ask: "recordDesk.askAnAdminHeld" };
    default:
      return null;
  }
}

/** The message key for a refusal this desk words itself, or null. */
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
