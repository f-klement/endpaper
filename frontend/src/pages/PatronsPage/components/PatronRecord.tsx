import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { useLibraryMode, usePreference } from "../../../app/hooks";
import {
  FeeKind,
  type Locale,
  PatronMessageKind,
  type PatronRecordOut,
  type RecordFeeOut,
  type RecordLoanOut,
} from "../../../api/generated/model";
import { Button, ErrorState, Modal, Spinner } from "../../../components";
import { ApiError } from "../../../api/mutator";
import { useTranslation, type MessageKey, type Translate } from "../../../i18n";
import { hourMinute, numericDate } from "../../../lib/date";
import { loanState, readingRoomText } from "../../../lib/loanState";
import { formatFee } from "../../../lib/money";
import { stationPreference } from "../../../lib/station";
import { calendarToday, hasExpired, patronListName } from "../../types";
import { OVERDUE, PROCESSING, REPLACEMENT, type LoanWords } from "../types";
import {
  ClaimedMark,
  LoanLossVerbs,
  LostMark,
  PaidByOthers,
  RefusedRequests,
  type LoanLossActions,
} from "../../components";
import LostCharge from "../../components/LostCharge";
import {
  useDueDateEdit,
  usePatronExport,
  usePatronRecord,
  usePatronRecordLoss,
  useRenewal,
  type UseDueDateEditResult,
} from "../hooks";
import BlocksBox from "./BlocksBox";
import NotesBox from "./NotesBox";
import PayForAnother from "./PayForAnother";
import PlaceHoldBox from "./PlaceHoldBox";
import RecordDesk from "./RecordDesk";

interface PatronRecordProps {
  patronId: number;
  /** The name the row showed, for the title while the record loads. */
  name: string;
  /** An admin edits and deletes notes and exports; a member reads and adds. */
  isAdmin: boolean;
  onClose: () => void;
}

/**
 * One patron's staff record (Q132): the desk's column, a desk that scans
 * copies and cards onto it (ticket 825 phase 8), the books out, the
 * returned loans retention keeps, every mail sent, what is owed, and the
 * staff notes.
 *
 * **No contact on it, for either viewer**: the server sends none, and an
 * admin reads contact on the register's row. The export is the admin's alone
 * (Q133); the server refuses it to a member whatever this offers.
 */
export default function PatronRecord({
  patronId,
  name,
  isAdmin,
  onClose,
}: PatronRecordProps) {
  const { t } = useTranslation();
  // Another card scanned on the record's desk opens that card's record here.
  // Kept beside the record it left, so a caller opening another patron
  // in this same dialog shows theirs rather than the card scanned before.
  const [switched, setSwitched] = useState<{ from: number; to: number }>();
  const shownId = switched?.from === patronId ? switched.to : patronId;
  // The pay view stands in for the record, and only for the record it opened
  // from, so a card scanned since never opens on another patron's payment.
  const [payingFor, setPayingFor] = useState<number | null>(null);
  const loaded = usePatronRecord(shownId);
  const record = loaded.record;
  const loadingName = shownId === patronId ? name : "";
  if (payingFor === shownId) {
    return (
      <Modal title={t("payForAnother.title")} onClose={onClose}>
        <PayForAnother patronId={shownId} onBack={() => setPayingFor(null)} />
      </Modal>
    );
  }
  return (
    <Modal
      title={t("patronRecord.title", {
        name: record ? patronListName(record) : loadingName,
      })}
      onClose={onClose}
    >
      {loaded.isLoading && <Spinner label={t("common.loading")} />}
      {loaded.error != null && (
        <ErrorState
          error={loaded.error}
          fallback={t("patronRecord.couldNotLoad")}
          onRetry={loaded.refetch}
        />
      )}
      {record && (
        <RecordBody
          record={record}
          isAdmin={isAdmin}
          onSwitch={(to) => setSwitched({ from: patronId, to })}
          onPay={() => setPayingFor(record.id)}
        />
      )}
    </Modal>
  );
}

function RecordBody({
  record,
  isAdmin,
  onSwitch,
  onPay,
}: {
  record: PatronRecordOut;
  isAdmin: boolean;
  onSwitch: (patronId: number) => void;
  onPay: () => void;
}) {
  const libraryMode = useLibraryMode();
  // A joined station is refused the pay view (Q162), so it is not offered one.
  const atStation = usePreference(stationPreference).value !== null;
  return (
    <div className="grid gap-4 text-sm">
      <DeskFacts record={record} />
      {record.renews_free && record.expires_on != null && (
        <RenewBox patronId={record.id} expiresOn={record.expires_on} />
      )}
      {(isAdmin || libraryMode) && (
        <RecordDesk
          key={record.id}
          patronId={record.id}
          isAdmin={isAdmin}
          onSwitch={onSwitch}
        />
      )}
      <OpenLoans
        patronId={record.id}
        loans={record.open_loans}
        isAdmin={isAdmin}
        libraryMode={libraryMode}
      />
      <History record={record} />
      <Refused record={record} />
      <Messages record={record} />
      <Owed
        record={record}
        onPay={libraryMode && !atStation ? onPay : undefined}
      />
      <PaidByOthersBox record={record} />
      <BlocksBox
        patronId={record.id}
        restriction={record.restriction}
        blocks={record.blocks}
        isAdmin={isAdmin}
      />
      <NotesBox patronId={record.id} notes={record.notes} isAdmin={isAdmin} />
      {libraryMode && <PlaceHoldBox patronId={record.id} isAdmin={isAdmin} />}
      {isAdmin && <ExportBox patronId={record.id} />}
    </div>
  );
}

const HEADING = "text-xs font-medium text-paper-700 dark:text-paper-300";
const QUIET = "text-xs text-paper-600 dark:text-paper-400";

/** The card's tail, the registration, the category, the fee mark and the account. */
function DeskFacts({ record }: { record: PatronRecordOut }) {
  const { t, locale } = useTranslation();
  const lines = [
    t("patrons.desk.cardTail", { digits: record.card_last_four }),
    expiryLine(record, t, locale),
    record.category == null
      ? null
      : t("patronRecord.category", { name: record.category }),
    record.fee_exempt === true ? t("patronRecord.feeExempt") : null,
    t(
      record.has_account ? "patronRecord.hasAccount" : "patronRecord.noAccount",
    ),
  ].filter((line): line is string => line !== null);
  return (
    <ul className={QUIET}>
      {lines.map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  );
}

/** Whether the registration holds on the reader's day, in words. */
function expiryLine(
  record: PatronRecordOut,
  t: Translate,
  locale: Locale,
): string {
  if (record.expires_on == null) return t("patrons.noExpiry");
  const expired = hasExpired(record, calendarToday(new Date()));
  return t(expired ? "patrons.expiredOn" : "patrons.validUntil", {
    date: numericDate(record.expires_on, locale),
  });
}

/**
 * When an open loan is due: the date, or for a reading room loan the hour it
 * is back by (ticket 848). The server sends `in_building` false for a copy
 * the viewer may not see, so a hidden copy never says which shelf it is on.
 */
function dueText(loan: RecordLoanOut, locale: Locale, t: Translate): string {
  if (loan.in_building) return readingRoomText(loan.due_at, locale, t);
  return t("patronRecord.due", { date: numericDate(loan.due_at, locale) });
}

/**
 * The books out, oldest first, each overdue one said so in words, each claimed
 * one marked. An admin declares a loan lost or takes a claim here (ticket 844);
 * a member reads the record and is offered neither, as the server refuses them.
 */
function OpenLoans({
  patronId,
  loans,
  isAdmin,
  libraryMode,
}: {
  patronId: number;
  loans: RecordLoanOut[];
  isAdmin: boolean;
  libraryMode: boolean;
}) {
  const { t } = useTranslation();
  const loss = usePatronRecordLoss(patronId);
  const dueEdit = useDueDateEdit(patronId);
  // An admin alone edits a due date here: a member edits only a loan made to
  // them (owner, Q388 of ticket 857), and a patron's record holds none.
  const mayEditDue = isAdmin;
  const actions = (loanId: number): LoanLossActions => ({
    mayDeclare: isAdmin,
    mayClaim: isAdmin && libraryMode,
    chargeBox: isAdmin && libraryMode ? LostCharge : undefined,
    isBusy: loss.busyIds.has(loanId),
    declareLost: loss.declareLost,
    claimReturned: loss.claimReturned,
    withdrawClaim: loss.withdrawClaim,
  });
  return (
    <section>
      <h3 className={HEADING}>{t("patrons.openLoans")}</h3>
      {loans.length === 0 ? (
        <p className={QUIET}>{t("patronRecord.nothingOut")}</p>
      ) : (
        <ul className="mt-0.5">
          {loans.map((loan) => (
            <OpenLoanLine
              key={loan.id}
              loan={loan}
              actions={actions(loan.id)}
              dueEdit={mayEditDue ? dueEdit : undefined}
            />
          ))}
        </ul>
      )}
      {loss.error != null && (
        <ErrorState error={loss.error} fallback={t("loans.lossFailed")} />
      )}
      {dueEdit.error != null && (
        <ErrorState
          error={dueRefusal(dueEdit.error, t)}
          fallback={t("patronRecord.couldNotChangeDue")}
        />
      )}
    </section>
  );
}

/**
 * A refused due date edit: a 422 is a day before today or past the hard due
 * date, since the date input sends nothing else malformed and a reading room
 * loan is not offered the edit.
 */
function dueRefusal(error: unknown, t: Translate): unknown {
  return error instanceof ApiError && error.status === 422
    ? t("patronRecord.dueRefused")
    : error;
}

/**
 * Change one open loan's due date: a button, then a date and Save. Not for a
 * reading room loan, due at closing, nor one claimed returned, which the
 * server refuses, nor a copy the viewer cannot see, whose loan the server
 * would not find.
 */
function DueEditor({
  loan,
  dueEdit,
}: {
  loan: RecordLoanOut;
  dueEdit: UseDueDateEditResult;
}) {
  const { t } = useTranslation();
  const [day, setDay] = useState<string | null>(null);
  if (loan.in_building || loan.book_id == null) return null;
  if (loan.claimed_returned_at != null) return null;
  if (day === null) {
    return (
      <Button size="sm" variant="ghost" onClick={() => setDay("")}>
        {t("patronRecord.changeDue")}
      </Button>
    );
  }
  function save(event: FormEvent) {
    event.preventDefault();
    if (day) dueEdit.edit(loan.id, day, () => setDay(null));
  }
  return (
    <form onSubmit={save} className="mt-1 flex items-end gap-2">
      <label className="block">
        <span className={QUIET}>{t("patronRecord.newDue")}</span>
        <input
          type="date"
          value={day}
          onChange={(event) => setDay(event.target.value)}
          className="block rounded-lg border border-paper-300 p-1 dark:border-paper-700"
        />
      </label>
      <Button
        size="sm"
        type="submit"
        disabled={day === "" || dueEdit.editingId === loan.id}
      >
        {t("common.save")}
      </Button>
      <Button size="sm" variant="ghost" onClick={() => setDay(null)}>
        {t("common.cancel")}
      </Button>
    </form>
  );
}

/** One book out: when it went, when it is due, and whether it is late or claimed. */
function OpenLoanLine({
  loan,
  actions,
  dueEdit,
}: {
  loan: RecordLoanOut;
  actions: LoanLossActions;
  /** The due date edit, for an admin. */
  dueEdit?: UseDueDateEditResult;
}) {
  const { t, locale } = useTranslation();
  const claimedAt = loan.claimed_returned_at ?? null;
  return (
    <li>
      <LoanTitle loan={loan} />{" "}
      <span className={QUIET}>
        {t("patrons.outSince", {
          date: numericDate(loan.loaned_at, locale),
        })}
        {loan.due_at != null && `, ${dueText(loan, locale, t)}`}
      </span>
      {loan.overdue === true && (
        <span className="ml-2 text-xs font-medium text-danger-600 dark:text-danger-300">
          {t("patronRecord.overdue")}
        </span>
      )}
      {claimedAt !== null && (
        <span className="ml-2">
          <ClaimedMark claimedAt={claimedAt} />
        </span>
      )}
      <LoanLossVerbs
        loanId={loan.id}
        claimed={claimedAt !== null}
        actions={actions}
      />
      {dueEdit && <DueEditor loan={loan} dueEdit={dueEdit} />}
    </li>
  );
}

/**
 * A loan's book, linked, or a copy the viewer may not see said as one: the
 * server nulls the title and the id together (Q132), and a blank would read
 * as a loan of nothing.
 */
function LoanTitle({ loan }: { loan: RecordLoanOut }) {
  const { t } = useTranslation();
  if (loan.book_id == null || loan.title == null) {
    return <span className="italic">{t("patronRecord.unseenCopy")}</span>;
  }
  return (
    <Link
      to={`/book/${loan.book_id}`}
      className="text-paper-900 hover:underline dark:text-paper-100"
    >
      {loan.title}
    </Link>
  );
}

/** The returned loans kept, newest first, and a line where more are kept than shown. */
function History({ record }: { record: PatronRecordOut }) {
  const { t } = useTranslation();
  return (
    <section>
      <h3 className={HEADING}>{t("patronRecord.history")}</h3>
      {record.history.length === 0 ? (
        <p className={QUIET}>{t("patronRecord.noHistory")}</p>
      ) : (
        <ul className="mt-0.5">
          {record.history.map((loan) => (
            <HistoryLine key={loan.id} loan={loan} />
          ))}
        </ul>
      )}
      {record.history_more && (
        <p className={`${QUIET} mt-1`}>
          {t("patronRecord.historyMore", { count: record.history.length })}
        </p>
      )}
    </section>
  );
}

/** The requests typed at a Lectern with this card that filed nothing (Q291); nothing while none. */
function Refused({ record }: { record: PatronRecordOut }) {
  const { t } = useTranslation();
  if (record.refused_requests.length === 0) return null;
  return (
    <section>
      <h3 className={HEADING}>{t("patronRecord.refusedRequests")}</h3>
      <RefusedRequests refused={record.refused_requests} />
    </section>
  );
}

/**
 * Each mail by the name the mail texts page gives it, so the two screens
 * agree; the five that page does not list by their own.
 */
const MESSAGE_KIND: Record<PatronMessageKind, MessageKey> = {
  [PatronMessageKind.patron_mail]: "mailTexts.message.patronOverdue",
  [PatronMessageKind.pickup_ready]: "mailTexts.message.ready",
  [PatronMessageKind.pickup_lapsing]: "mailTexts.message.lapsing",
  [PatronMessageKind.due_soon]: "mailTexts.message.dueSoon",
  [PatronMessageKind.auto_renewal]: "mailTexts.message.autoRenewal",
  [PatronMessageKind.expiry]: "mailTexts.message.expiry",
  [PatronMessageKind.contact_changed]:
    "patronRecord.messageKind.contactChanged",
  [PatronMessageKind.email_changed]: "patronRecord.messageKind.emailChanged",
  [PatronMessageKind.email_code]: "patronRecord.messageKind.emailCode",
  [PatronMessageKind.invite_code]: "mailTexts.message.invite",
  [PatronMessageKind.reset_code]: "mailTexts.message.reset",
  [PatronMessageKind.password_changed]: "mailTexts.message.passwordChanged",
  [PatronMessageKind.typed_request]: "patronRecord.messageKind.typedRequest",
  [PatronMessageKind.overdue_letter]: "patronRecord.messageKind.overdueLetter",
};

/** Every mail sent to the patron (ticket 891, Q353), newest first: which and when; nothing while none. */
function Messages({ record }: { record: PatronRecordOut }) {
  const { t, locale } = useTranslation();
  if (record.messages.length === 0) return null;
  return (
    <section>
      <h3 className={HEADING}>{t("patronRecord.messages")}</h3>
      <ul className="mt-0.5">
        {/* Keyed by what the row says, for `RefusedRequests`' reason. */}
        {record.messages.map((row) => (
          <li key={`${row.sent_at}-${row.kind}`}>
            {t("patronRecord.messageLine", {
              date: numericDate(row.sent_at, locale),
              time: hourMinute(row.sent_at, locale),
              what: t(MESSAGE_KIND[row.kind]),
            })}
          </li>
        ))}
      </ul>
      {record.messages_more && (
        <p className={`${QUIET} mt-1`}>
          {t("patronRecord.messagesMore", { count: record.messages.length })}
        </p>
      )}
    </section>
  );
}

/**
 * One loan that ended: back, or lost where it was declared lost (ticket 844),
 * which closes it at the same instant and so must never read as back.
 */
function HistoryLine({ loan }: { loan: RecordLoanOut }) {
  const { t, locale } = useTranslation();
  const { returnedOn, lostOn } = loanState(loan);
  const out = numericDate(loan.loaned_at, locale);
  return (
    <li>
      <LoanTitle loan={loan} />{" "}
      <span className={QUIET}>
        {lostOn === null
          ? t("patronRecord.returned", {
              out,
              back: numericDate(returnedOn, locale),
            })
          : t("patronRecord.lost", { out, lost: numericDate(lostOn, locale) })}
      </span>
      {lostOn !== null && (
        <span className="ml-2">
          <LostMark />
        </span>
      )}
    </li>
  );
}

/**
 * What is owed, whether it blocks lending, and each open fee. Nothing while
 * no fee was ever charged, which a household always is. `onPay`, where the
 * desk may take money for this patron from another person, offers the pay
 * view while something is owed.
 */
function Owed({
  record,
  onPay,
}: {
  record: PatronRecordOut;
  onPay?: () => void;
}) {
  const { t, locale } = useTranslation();
  const currency = record.currency;
  if (currency == null) return null;
  const money = (minor: number) => formatFee(minor, currency, null, locale);
  return (
    <section>
      <h3 className={HEADING}>{t("patronFees.title")}</h3>
      <p className="font-medium text-paper-900 dark:text-paper-100">
        {record.owed_minor > 0
          ? t("patronFees.owed", { amount: money(record.owed_minor) })
          : t("patronFees.nothingOwed")}
      </p>
      {record.blocks_lending && (
        <p className="text-xs font-medium text-danger-600 dark:text-danger-300">
          {t("patronRecord.blocksLending")}
        </p>
      )}
      <ul className="mt-0.5">
        {record.open_fees.map((fee) => (
          <li key={fee.id} className={QUIET}>
            {t("patronRecord.feeLine", {
              what: feeWhat(fee, t),
              owed: money(fee.owed_minor),
            })}
          </li>
        ))}
      </ul>
      {onPay !== undefined && record.owed_minor > 0 && (
        <div className="mt-2">
          <Button size="sm" variant="secondary" onClick={onPay}>
            {t("payForAnother.open")}
          </Button>
        </div>
      )}
    </section>
  );
}

/** What other people paid for this patron at the desk (Q161); nothing while none. */
function PaidByOthersBox({ record }: { record: PatronRecordOut }) {
  const { t } = useTranslation();
  if (record.paid_by_others.length === 0) return null;
  return (
    <section>
      <h3 className={HEADING}>{t("paidByOthers.title")}</h3>
      <PaidByOthers payments={record.paid_by_others} />
    </section>
  );
}

/**
 * What a fee is for, by kind. A fee on a loan without a title is a copy the
 * viewer may not see or a loan retention removed; either way it reads by its
 * kind alone. Keyed by every kind, so a new one fails typecheck here.
 */
const FEE_WHAT: Record<FeeKind, (fee: RecordFeeOut, t: Translate) => string> = {
  [FeeKind.manual]: (_fee, t) => t("patronFees.manual"),
  [FeeKind.overdue]: (fee, t) => onLoan(fee, t, OVERDUE),
  [FeeKind.card_fee]: (_fee, t) => t("patronFees.cardFee"),
  [FeeKind.replacement]: (fee, t) => onLoan(fee, t, REPLACEMENT),
  [FeeKind.processing]: (fee, t) => onLoan(fee, t, PROCESSING),
};

function onLoan(fee: RecordFeeOut, t: Translate, words: LoanWords): string {
  return fee.title == null
    ? t(words.untitled)
    : t(words.titled, { title: fee.title });
}

function feeWhat(fee: RecordFeeOut, t: Translate): string {
  return FEE_WHAT[fee.kind](fee, t);
}

/** The renewal's refusals, by the `code` the server sent. */
const RENEWAL_REFUSALS: Readonly<Record<string, MessageKey>> = {
  no_expiry: "patronRecord.renewRefused.noExpiry",
  card_fee_charges: "patronRecord.renewRefused.cardFeeCharges",
  card_fee_open: "patronRecord.renewRefused.cardFeeOpen",
  not_due: "patronRecord.renewRefused.notDue",
  registration_moved: "patronRecord.renewRefused.moved",
};

function renewalRefusal(error: unknown, t: Translate): unknown {
  if (!(error instanceof ApiError) || error.code === undefined) return error;
  const key = RENEWAL_REFUSALS[error.code];
  return key === undefined ? error : t(key);
}

/**
 * Renew a registration no card fee is charged for, a year on (ticket 877),
 * for any viewer of the record: an admin, or a member in library mode, as
 * registration and the card fee are (Q231, Q267). Offered only where the
 * server says `renews_free`: from 30 days before the end, and never while a
 * card fee is charged or unsettled, whose payment renews.
 */
function RenewBox({
  patronId,
  expiresOn,
}: {
  patronId: number;
  expiresOn: string;
}) {
  const { t } = useTranslation();
  const renewal = useRenewal(patronId);
  return (
    <section>
      <Button
        size="sm"
        variant="secondary"
        disabled={renewal.isRenewing}
        onClick={() => renewal.renew(expiresOn)}
      >
        {t(renewal.isRenewing ? "patronRecord.renewing" : "patronRecord.renew")}
      </Button>
      {renewal.error != null && (
        <div className="mt-2">
          <ErrorState
            error={renewalRefusal(renewal.error, t)}
            fallback={t("patronRecord.couldNotRenew")}
          />
        </div>
      )}
    </section>
  );
}

/** The admin's right of access export: one JSON file (Q133). */
function ExportBox({ patronId }: { patronId: number }) {
  const { t } = useTranslation();
  const exported = usePatronExport(patronId);
  return (
    <section className="border-t border-paper-200 pt-3 dark:border-paper-700">
      <p className={`${QUIET} mb-2`}>{t("patronRecord.exportExplain")}</p>
      <Button
        size="sm"
        variant="secondary"
        disabled={exported.isDownloading}
        onClick={exported.download}
      >
        {t(
          exported.isDownloading
            ? "patronRecord.exporting"
            : "patronRecord.export",
        )}
      </Button>
      {exported.error != null && (
        <div className="mt-2">
          <ErrorState
            error={exported.error}
            fallback={t("patronRecord.couldNotExport")}
          />
        </div>
      )}
    </section>
  );
}
