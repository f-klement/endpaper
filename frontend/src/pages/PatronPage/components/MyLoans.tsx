import { useState } from "react";

import type {
  Locale,
  PatronCardLoanOut,
  PatronCardOut,
  PatronHoldOut,
  PatronNotices,
  RestrictionOut,
} from "../../../api/generated/model";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation, type MessageKey, type Translate } from "../../../i18n";
import { longMonthDate } from "../../../lib/date";
import { loanState, readingRoomText } from "../../../lib/loanState";
import { localDay } from "../../../lib/openingHours";
import {
  usePatronCard,
  usePatronWaiting,
  type RenewRefusal,
  type UsePatronCardResult,
  type UsePatronWaitingResult,
} from "../hooks";
import { PaidByOthers, RefusedRequests } from "../../components";
import HoldDates from "./HoldDates";

const REFUSAL_TEXT: Record<RenewRefusal, MessageKey> = {
  renewalsExhausted: "patron.loans.refused.renewalsExhausted",
  tooSoon: "patron.loans.refused.tooSoon",
  noLoanPeriod: "patron.loans.refused.noLoanPeriod",
  renewedJustNow: "patron.loans.refused.renewedJustNow",
  wanted: "patron.loans.refused.wanted",
  readingRoom: "patron.loans.refused.readingRoom",
  claimedReturned: "patron.loans.refused.claimedReturned",
  feeBlocked: "patron.loans.refused.feeBlocked",
  gone: "patron.loans.refused.gone",
  other: "patron.loans.refused.other",
};

const HEADING =
  "text-sm font-semibold uppercase tracking-wide text-paper-600 dark:text-paper-400";
const QUIET = "text-sm text-paper-600 dark:text-paper-400";

/**
 * The signed in patron's own loans: the limits of their terms, what is out,
 * with its due date and the renewals left, what came back, and the switch
 * that forgets it. **Title and
 * author only**, which is all the server sends of a copy: never its shelf, so
 * a private copy lent to the patron does not say where it stands.
 */
export default function MyLoans({
  signedIn,
  atLectern = false,
}: {
  signedIn: boolean;
  /** A Lectern is a shared terminal, so its card offers no switch of the mails (ticket 878). */
  atLectern?: boolean;
}) {
  const { t } = useTranslation();
  const card = usePatronCard(signedIn);

  if (card.card === undefined) {
    return card.error != null ? (
      <ErrorState
        error={card.error}
        fallback={t("patron.loans.couldNotLoad")}
      />
    ) : (
      <Spinner label={t("common.loading")} />
    );
  }
  return (
    <div className="space-y-5">
      <Blocked card={card.card} />
      <Limits card={card.card} />
      <OnLoan card={card} loans={card.card.open} />
      <Waiting signedIn={signedIn} />
      <Refused card={card.card} />
      <PaidForYou card={card.card} />
      <Returned card={card.card} />
      <Forgetting card={card} loans={card.card} />
      {!atLectern && <Mails card={card} notices={card.card.notices} />}
    </div>
  );
}

/**
 * The block stopping the patron borrowing (ticket 851), first, so the card
 * says it before the desk does: until a last day, until lifted, or while loans
 * are overdue, with the message staff gave them. Never the reason, which the
 * server does not send.
 */
function Blocked({ card }: { card: PatronCardOut }) {
  const { t, locale } = useTranslation();
  const restriction = card.restriction;
  if (restriction === null) return null;
  return (
    <div
      role="status"
      className="rounded-xl border border-danger-300 px-3 py-2"
    >
      <p className="text-sm font-medium text-danger-600">
        {blockedText(restriction, t, locale)}
      </p>
      {restriction.message !== null && (
        <p className="text-sm whitespace-pre-wrap break-words">
          {t("patron.blocked.message", { message: restriction.message })}
        </p>
      )}
    </div>
  );
}

function blockedText(
  restriction: RestrictionOut,
  t: Translate,
  locale: Locale,
): string {
  if (restriction.kind === "overdue") return t("patron.blocked.overdue");
  if (restriction.ends_on === null) return t("patron.blocked.untilLifted");
  return t("patron.blocked.until", {
    date: longMonthDate(restriction.ends_on, locale),
  });
}

/**
 * How many loans and open requests the patron's own terms allow, each left out
 * where the terms set no limit, and the line itself where they set neither.
 * The figures alone: the server never says which category set them (Q144).
 */
function Limits({ card }: { card: PatronCardOut }) {
  const { t } = useTranslation();
  const key = limitsText(card.loan_limit, card.request_limit);
  if (key === null) return null;
  return (
    <p className={QUIET}>
      {t(key, {
        loans: card.loan_limit ?? "",
        requests: card.request_limit ?? "",
      })}
    </p>
  );
}

function limitsText(
  loans: number | null,
  requests: number | null,
): MessageKey | null {
  if (loans === null) {
    return requests === null ? null : "patron.limits.requests";
  }
  return requests === null ? "patron.limits.loans" : "patron.limits.both";
}

function OnLoan({
  card,
  loans,
}: {
  card: UsePatronCardResult;
  loans: PatronCardLoanOut[];
}) {
  const { t } = useTranslation();
  return (
    <section className="space-y-2">
      <h3 className={HEADING}>{t("patron.loans.title")}</h3>
      {loans.length === 0 ? (
        <p className={QUIET}>{t("patron.loans.none")}</p>
      ) : (
        <ul className="space-y-3">
          {loans.map((loan) => (
            <OpenLoan key={loan.id} card={card} loan={loan} />
          ))}
        </ul>
      )}
    </section>
  );
}

function OpenLoan({
  card,
  loan,
}: {
  card: UsePatronCardResult;
  loan: PatronCardLoanOut;
}) {
  const { t } = useTranslation();
  const title = loan.title ?? t("patron.loans.removed");
  const refused =
    card.renewRefused?.loanId === loan.id ? card.renewRefused.refusal : null;

  return (
    <li className="space-y-1">
      <Titled title={title} author={loan.author} />
      <DueLine loan={loan} />
      <Claimed loan={loan} />
      <RenewalsLeft loan={loan} />
      {renewable(loan) && <RenewOrWhy card={card} loan={loan} title={title} />}
      {refused !== null && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-400">
          {t(REFUSAL_TEXT[refused])}
        </p>
      )}
    </li>
  );
}

/**
 * Whether the card offers a renewal. A removed copy cannot be renewed (the
 * server answers 404), and a loan with no renewals left is refused; neither is
 * offered.
 */
function renewable(loan: PatronCardLoanOut): boolean {
  return loan.title !== null && (loan.renewals_left ?? 0) > 0;
}

/**
 * Renew, or in its place why not: a loan already due at its terms' hard due
 * date (Q318), where a renewal would add nothing, or the day the wait ends.
 */
function RenewOrWhy({
  card,
  loan,
  title,
}: {
  card: UsePatronCardResult;
  loan: PatronCardLoanOut;
  title: string;
}) {
  const { t } = useTranslation();
  if (loan.at_hard_due_date)
    return <p className={QUIET}>{t("patron.loans.atHardDueDate")}</p>;
  if (loan.renewable_from) return <RenewableFrom from={loan.renewable_from} />;
  return <RenewButton card={card} loan={loan} title={title} />;
}

/**
 * In place of Renew while the loan rule's wait runs (Q317): the server would
 * refuse the renewal as too soon, so the card names the day it opens instead.
 */
function RenewableFrom({ from }: { from: string }) {
  const { t, locale } = useTranslation();
  return (
    <p className={QUIET}>
      {t("patron.loans.renewableFrom", { date: longMonthDate(from, locale) })}
    </p>
  );
}

/**
 * When the loan is due: the date, or for a loan lent for the day in the
 * reading room the hour it is back by (ticket 848).
 */
export function DueLine({ loan }: { loan: PatronCardLoanOut }) {
  const { t, locale } = useTranslation();
  return (
    <p className="text-sm text-paper-700 dark:text-paper-300">
      {dueText(loan, locale, t)}
      {loan.overdue && (
        <span className="ml-2 font-semibold text-red-700 dark:text-red-400">
          {t("patron.loans.overdue")}
        </span>
      )}
    </p>
  );
}

function dueText(
  loan: PatronCardLoanOut,
  locale: Locale,
  t: Translate,
): string {
  if (loan.in_building) return readingRoomText(loan.due_at, locale, t);
  return loan.due_at
    ? t("patron.loans.due", { date: longMonthDate(loan.due_at, locale) })
    : t("patron.loans.noDue");
}

/**
 * The day the patron told the desk this loan came back, while nobody has found
 * it (ticket 844): the loan stays out and is no longer chased. Never who wrote
 * the claim down, which the server does not send.
 */
function Claimed({ loan }: { loan: PatronCardLoanOut }) {
  const { t, locale } = useTranslation();
  if (!loan.claimed_returned_at) return null;
  return (
    <p className={QUIET}>
      {t("patron.loans.claimed", {
        date: longMonthDate(loan.claimed_returned_at, locale),
      })}
    </p>
  );
}

/** Dropped for a reading room loan, which is never renewed and says so on its due line. */
function RenewalsLeft({ loan }: { loan: PatronCardLoanOut }) {
  const { t } = useTranslation();
  if (loan.renewals_left === null || !loan.due_at || loan.in_building)
    return null;
  return (
    <p className={QUIET}>
      {t("patron.loans.renewalsLeft", { count: loan.renewals_left })}
    </p>
  );
}

function RenewButton({
  card,
  loan,
  title,
}: {
  card: UsePatronCardResult;
  loan: PatronCardLoanOut;
  title: string;
}) {
  const { t } = useTranslation();
  return (
    <button
      type="button"
      onClick={() => card.renew(loan.id)}
      disabled={card.renewingId !== null}
      aria-label={t("patron.loans.renewTitle", { title })}
      className="px-3 py-1.5 rounded-lg border border-paper-200 text-sm font-semibold text-paper-800 hover:bg-paper-50 dark:border-paper-700 dark:text-paper-100 dark:hover:bg-paper-800"
    >
      {card.renewingId === loan.id
        ? t("patron.loans.renewing")
        : t("patron.loans.renew")}
    </button>
  );
}

/**
 * The titles the patron waits for, each with their own place in line and
 * nothing of anybody else's (ticket 843, phase 5). Drawn once the list is in;
 * the loans' own spinner stands for both until then.
 */
function Waiting({ signedIn }: { signedIn: boolean }) {
  const { t } = useTranslation();
  const waiting = usePatronWaiting(signedIn);
  if (waiting.waiting === undefined) {
    return waiting.error != null ? (
      <ErrorState
        error={waiting.error}
        fallback={t("patron.waiting.couldNotLoad")}
      />
    ) : null;
  }
  return (
    <section className="space-y-2">
      <h3 className={HEADING}>{t("patron.waiting.title")}</h3>
      {waiting.waiting.length === 0 ? (
        <p className={QUIET}>{t("patron.waiting.none")}</p>
      ) : (
        <ul className="space-y-3">
          {waiting.waiting.map((hold) => (
            <WaitingFor key={hold.id} waiting={waiting} hold={hold} />
          ))}
        </ul>
      )}
    </section>
  );
}

function WaitingFor({
  waiting,
  hold,
}: {
  waiting: UsePatronWaitingResult;
  hold: PatronHoldOut;
}) {
  const { t, locale } = useTranslation();
  // A pause whose day has passed suspends nothing, so it is not shown.
  const [today] = useState(() => localDay(new Date()));
  return (
    <li className="space-y-1">
      <Titled title={hold.title} author={hold.author} />
      <p className="text-sm font-semibold text-paper-800 dark:text-paper-200">
        {t("patron.waiting.position", { position: hold.position })}
      </p>
      <p className={QUIET}>
        {t("patron.waiting.since", {
          date: longMonthDate(hold.placed_at, locale),
        })}
      </p>
      {hold.not_wanted_after && (
        <p className={QUIET}>
          {t("patron.waiting.notWantedAfter", {
            date: longMonthDate(hold.not_wanted_after, locale),
          })}
        </p>
      )}
      {hold.suspended_until && hold.suspended_until >= today && (
        <p className={QUIET}>
          {t("patron.waiting.suspendedUntil", {
            date: longMonthDate(hold.suspended_until, locale),
          })}
        </p>
      )}
      <HoldDates waiting={waiting} hold={hold} />
      <LeaveButton waiting={waiting} hold={hold} />
      {waiting.leaveFailedId === hold.id && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-400">
          {t("patron.waiting.couldNotLeave")}
        </p>
      )}
    </li>
  );
}

/**
 * Two taps: the first asks, the second leaves. A place given up is not given
 * back, since anybody behind moves up at once.
 */
function LeaveButton({
  waiting,
  hold,
}: {
  waiting: UsePatronWaitingResult;
  hold: PatronHoldOut;
}) {
  const { t } = useTranslation();
  const [armed, setArmed] = useState(false);
  return (
    <button
      type="button"
      onClick={() => (armed ? waiting.leave(hold.id) : setArmed(true))}
      disabled={waiting.leavingId !== null}
      aria-label={t(
        armed ? "patron.waiting.leaveSure" : "patron.waiting.leaveTitle",
        {
          title: hold.title,
        },
      )}
      className="px-3 py-1.5 rounded-lg border border-paper-200 text-sm font-semibold text-paper-800 hover:bg-paper-50 dark:border-paper-700 dark:text-paper-100 dark:hover:bg-paper-800"
    >
      {leaveLabel(waiting.leavingId === hold.id, armed, t)}
    </button>
  );
}

function leaveLabel(leaving: boolean, armed: boolean, t: Translate): string {
  if (leaving) return t("patron.waiting.leaving");
  return t(armed ? "patron.waiting.leaveAgain" : "patron.waiting.leave");
}

/**
 * The requests made with this card at a Lectern that filed nothing (Q291).
 * Nothing while there are none, which is nearly always.
 */
function Refused({ card }: { card: PatronCardOut }) {
  const { t } = useTranslation();
  if (card.refused_requests.length === 0) return null;
  return (
    <section className="space-y-2">
      <h3 className={HEADING}>{t("patron.refused.title")}</h3>
      <p className={QUIET}>{t("patron.refused.hint")}</p>
      <RefusedRequests refused={card.refused_requests} />
    </section>
  );
}

/**
 * What other people paid toward the patron's fees at the desk (Q161), each
 * with its day and amount and the payer where they agreed to be named.
 * Nothing while there are none.
 */
function PaidForYou({ card }: { card: PatronCardOut }) {
  const { t } = useTranslation();
  if (card.paid_by_others.length === 0) return null;
  return (
    <section className="space-y-2">
      <h3 className={HEADING}>{t("paidByOthers.title")}</h3>
      <PaidByOthers payments={card.paid_by_others} />
    </section>
  );
}

function Returned({
  card,
}: {
  card: NonNullable<UsePatronCardResult["card"]>;
}) {
  const { t } = useTranslation();
  const empty = card.forgets_returned_loans
    ? "patron.history.forgotten"
    : "patron.history.none";

  return (
    <section className="space-y-2">
      <h3 className={HEADING}>{t("patron.history.title")}</h3>
      {card.history.length === 0 ? (
        <p className={QUIET}>{t(empty)}</p>
      ) : (
        <ul className="space-y-3">
          {card.history.map((loan) => (
            <ReturnedLoan key={loan.id} loan={loan} />
          ))}
        </ul>
      )}
      {card.history_total > card.history.length && (
        <p className={QUIET}>
          {t("patron.history.more", {
            shown: card.history.length,
            total: card.history_total,
          })}
        </p>
      )}
      {card.history_days !== null && (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("patron.history.kept", { count: card.history_days })}
        </p>
      )}
    </section>
  );
}

function ReturnedLoan({ loan }: { loan: PatronCardLoanOut }) {
  const { t, locale } = useTranslation();
  return (
    <li className="space-y-1">
      <Titled
        title={loan.title ?? t("patron.loans.removed")}
        author={loan.author}
      />
      <p className={QUIET}>{endedText(loan, locale, t)}</p>
    </li>
  );
}

/**
 * How a loan ended: lost where the desk declared it lost (ticket 844), which
 * closes it with a return stamp at the same instant, else returned.
 */
function endedText(
  loan: PatronCardLoanOut,
  locale: Locale,
  t: Translate,
): string {
  const loaned = longMonthDate(loan.loaned_at, locale);
  const { returnedOn, lostOn } = loanState(loan);
  if (lostOn) {
    return t("patron.history.lost", {
      loaned,
      lost: longMonthDate(lostOn, locale),
    });
  }
  return t("patron.history.dates", {
    loaned,
    returned: longMonthDate(returnedOn, locale),
  });
}

function Forgetting({
  card,
  loans,
}: {
  card: UsePatronCardResult;
  loans: NonNullable<UsePatronCardResult["card"]>;
}) {
  const { t } = useTranslation();
  const forgets = loans.forgets_returned_loans;
  const historyTotal = loans.history_total;
  return (
    <section className="space-y-1">
      <label className="flex items-start gap-2 text-sm text-paper-800 dark:text-paper-100">
        <input
          type="checkbox"
          checked={forgets}
          disabled={card.isSettingForgetting}
          onChange={(event) => {
            const on = event.target.checked;
            if (confirmsForgetting(on, historyTotal, t)) card.setForgetting(on);
          }}
          className="mt-0.5"
        />
        <span>{t("patron.forget.label")}</span>
      </label>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("patron.forget.explain")}
      </p>
      {card.forgettingError != null && (
        <ErrorState
          error={card.forgettingError}
          fallback={t("patron.forget.couldNotSave")}
        />
      )}
    </section>
  );
}

/**
 * Whether the switch goes ahead. Switching on anonymises every returned loan
 * at once and for good; switching off erases nothing, so only "on" asks, and
 * only when there is a history to lose.
 */
function confirmsForgetting(
  on: boolean,
  historyTotal: number,
  t: Translate,
): boolean {
  if (!on || historyTotal === 0) return true;
  return confirm(t("patron.forget.confirm", { count: historyTotal }));
}

/** The courtesy mails a patron may turn off, each with its label (ticket 878). */
const MAILS: readonly { field: keyof PatronNotices; label: MessageKey }[] = [
  { field: "wants_pickup_mail", label: "patron.mails.pickup" },
  { field: "wants_due_soon_mail", label: "patron.mails.dueSoon" },
  { field: "wants_expiry_mail", label: "patron.mails.expiry" },
];

/**
 * The opt out of the automatic renewal (ticket 854), offered only where the
 * patron's terms renew a loan by itself, since elsewhere it would do nothing.
 */
const AUTO_RENEWAL: { field: keyof PatronNotices; label: MessageKey } = {
  field: "wants_auto_renewal",
  label: "patron.mails.autoRenewal",
};

/**
 * Which courtesy mails the patron takes, and whether loans renew by
 * themselves where their terms do. Each box sends them all, as the
 * server takes them; the overdue notice and the account mails have no box.
 */
function Mails({
  card,
  notices,
}: {
  card: UsePatronCardResult;
  notices: PatronNotices;
}) {
  const { t } = useTranslation();
  const boxes = card.card?.auto_renews ? [...MAILS, AUTO_RENEWAL] : MAILS;
  return (
    <fieldset className="space-y-1">
      <legend className="text-sm font-medium text-paper-800 dark:text-paper-100">
        {t("patron.mails.heading")}
      </legend>
      {boxes.map(({ field, label }) => (
        <label
          key={field}
          className="flex items-start gap-2 text-sm text-paper-800 dark:text-paper-100"
        >
          <input
            type="checkbox"
            checked={notices[field]}
            disabled={card.isSettingNotices}
            onChange={(event) =>
              card.setNotices({ ...notices, [field]: event.target.checked })
            }
            className="mt-0.5"
          />
          <span>{t(label)}</span>
        </label>
      ))}
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("patron.mails.explain")}
      </p>
      {card.noticesError != null && (
        <ErrorState
          error={card.noticesError}
          fallback={t("patron.mails.couldNotSave")}
        />
      )}
    </fieldset>
  );
}

function Titled({
  title,
  author,
}: {
  title: string;
  author: string | null | undefined;
}) {
  return (
    <p className="text-sm">
      <span className="font-semibold text-paper-900 dark:text-paper-100">
        {title}
      </span>
      {author && (
        <span className="block text-paper-700 dark:text-paper-300">
          {author}
        </span>
      )}
    </p>
  );
}
