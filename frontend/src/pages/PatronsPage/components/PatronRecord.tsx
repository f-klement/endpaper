import { useState } from "react";
import { Link } from "react-router-dom";

import { useLibraryMode } from "../../../app/hooks";
import {
  FeeKind,
  type Locale,
  type PatronRecordOut,
  type RecordFeeOut,
  type RecordLoanOut,
} from "../../../api/generated/model";
import { Button, ErrorState, Modal, Spinner } from "../../../components";
import { useTranslation, type Translate } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import { loanState, readingRoomText } from "../../../lib/loanState";
import { formatFee } from "../../../lib/money";
import { calendarToday, hasExpired, patronListName } from "../../types";
import { OVERDUE, PROCESSING, REPLACEMENT, type LoanWords } from "../types";
import {
  ClaimedMark,
  LoanLossVerbs,
  LostMark,
  RefusedRequests,
  type LoanLossActions,
} from "../../components";
import LostCharge from "../../components/LostCharge";
import {
  usePatronExport,
  usePatronRecord,
  usePatronRecordLoss,
} from "../hooks";
import NotesBox from "./NotesBox";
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
 * returned loans retention keeps, what is owed, and the staff notes.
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
  const loaded = usePatronRecord(shownId);
  const record = loaded.record;
  const loadingName = shownId === patronId ? name : "";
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
        />
      )}
    </Modal>
  );
}

function RecordBody({
  record,
  isAdmin,
  onSwitch,
}: {
  record: PatronRecordOut;
  isAdmin: boolean;
  onSwitch: (patronId: number) => void;
}) {
  const libraryMode = useLibraryMode();
  return (
    <div className="grid gap-4 text-sm">
      <DeskFacts record={record} />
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
      <Owed record={record} />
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
            />
          ))}
        </ul>
      )}
      {loss.error != null && (
        <ErrorState error={loss.error} fallback={t("loans.lossFailed")} />
      )}
    </section>
  );
}

/** One book out: when it went, when it is due, and whether it is late or claimed. */
function OpenLoanLine({
  loan,
  actions,
}: {
  loan: RecordLoanOut;
  actions: LoanLossActions;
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
 * no fee was ever charged, which a household always is.
 */
function Owed({ record }: { record: PatronRecordOut }) {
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
