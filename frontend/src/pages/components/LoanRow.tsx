import { Link } from "react-router-dom";

import type { LoanOut } from "../../api/generated/model";
import { useTranslation, type Translate } from "../../i18n";
import { hourMinute, numericDate } from "../../lib/date";
import { loanState, overdueText } from "../../lib/loanState";
import { Button } from "../../components";
import CoverImage from "./CoverImage";
import LoanLossVerbs, { ClaimedMark, type LoanLossActions } from "./LoanLoss";
import { patronFullName } from "../types";

interface LoanRowProps {
  loan: LoanOut;
  isReturning: boolean;
  onMarkReturned: (loanId: number) => void;
  /**
   * Declare lost and the claim's verbs, on an open loan, where the screen
   * offers them; nothing where it is left out (ticket 844).
   */
  loss?: LoanLossActions;
}

/**
 * One lending record. Presentational, drawn by the loans page and the overdue
 * page (#102), which is why it lives here rather than in either of them.
 *
 * **An overdue row is marked twice, and neither mark is colour alone.** The
 * whole card is outlined in `danger-500` with the left side four times as
 * thick, and the badge below the borrower names the date the book was due. A
 * reader who cannot tell the two frames apart still reads the badge.
 *
 * `border-l-4 border-danger-500` reads as a left bar and is not one: the width
 * applies to the left, the colour applies to all four sides. Calling it an edge
 * bar is what the comment said before, and it would have sent somebody looking
 * for the three sides they thought were missing.
 *
 * **The overdue badge can wrap to two lines and cannot overflow sideways.**
 * It carries a day count and a date now, so it is the widest thing on the
 * card: "14 days overdue, since 21/08/2026" in English. The bound is readable
 * off the classes rather than needing a pixel measurement: the badge is
 * `inline-block` with no `whitespace-nowrap`, inside a `flex-1 min-w-0`
 * column, so the worst case is a pill on two lines and never a card that
 * scrolls.
 *
 * **Whether the book is back comes from `lib/loanState.ts`.** Every branch on
 * this card that turns on it reads the one answer, rather than the column.
 *
 * **The two day counts come from the server, not from the dates beside them.**
 * `days_out` and `days_overdue` are computed in `backend/lending.py`, which is
 * also what the overdue digest reads, so a row here and a reminder sent to a
 * chat cannot disagree about the same loan. Recomputing them from `loaned_at`
 * in the browser would put a second definition of a whole day in a second
 * timezone.
 *
 * **A reading room loan wears a "Reading room" pill on every row, open,
 * overdue or back** (ticket 848), read off the loan's own `in_building` so a
 * shelf marked otherwise later never relabels it. Its deadline line gives the
 * hour, not the date: it is lent for the day and due at that day's closing.
 *
 * `danger-500` rather than the `danger-300` / `danger-700` pair this card
 * carried before, and the reason is measured: on the default palette that pair
 * is **1.89:1** on the light card and **2.18:1** on the dark one, against the
 * 3.0 WCAG 1.4.11 asks of a non-text indicator. It was an edge nobody could
 * see doing the whole job of saying which loans to chase, which is the same
 * defect `OverdueBanner` records in its own dark border. `danger-500` measures
 * 4.70:1 and 4.51:1 on the same two surfaces, and it is a pairing
 * `frontend/tests/theme/palettes.test.ts` already asserts at 4.5 for **every**
 * palette in **both** modes (`danger-500 text on the card`), so a palette added
 * later cannot quietly drop it below the floor.
 */
export default function LoanRow({
  loan,
  isReturning,
  onMarkReturned,
  loss,
}: LoanRowProps) {
  const { t, locale } = useTranslation();
  // The one read of the return stamp this component makes. Both facts come out
  // of `loanState` together, so no two of the places below can disagree about
  // the same row.
  const { isOpen, returnedOn, lostOn } = loanState(loan);

  return (
    <div className={`card p-4 ${frameClass(isOpen, loan.is_overdue)}`}>
      <div className="flex gap-3">
        <Link to={`/book/${loan.book_id}`} className="shrink-0">
          <CoverImage
            src={loan.book?.cover_url}
            alt={loan.book?.title ?? ""}
            className="w-12 h-16 object-cover rounded shadow-sm bg-accent-100"
          />
        </Link>

        <div className="flex-1 min-w-0">
          <BookHeading loan={loan} />
          <p className="text-xs text-paper-600 mt-1 dark:text-paper-400">
            {borrowerLine(loan, t)}
          </p>
          <PastTheLimit loan={loan} />
          <ReadingRoomMark loan={loan} />
          <Claim loan={loan} isOpen={isOpen} />
          <Deadline loan={loan} isOpen={isOpen} />
          <TimeOut loan={loan} isOpen={isOpen} />
          <p className="text-xs text-paper-600 dark:text-paper-400">
            {numericDate(loan.loaned_at, locale)}
            {/* The date out of `lib/loanState.ts`, which is also what the rest
                of the card branches on, so this line cannot name a return the
                card is still drawing as open. It is null or a printable date
                and never anything else falsy, which is what makes the `&&`
                safe: React prints a falsy number as text. */}
            {returnedOn && <ClosedOn returnedOn={returnedOn} lostOn={lostOn} />}
          </p>
        </div>
      </div>

      {isOpen && (
        <Button
          variant="secondary"
          fullWidth
          className="mt-3"
          isLoading={isReturning}
          onClick={() => onMarkReturned(loan.id)}
        >
          {t("loans.markReturned")}
        </Button>
      )}
      {isOpen && loss && (
        <LoanLossVerbs
          loanId={loan.id}
          claimed={loan.claimed_returned_at != null}
          actions={loss}
        />
      )}
    </div>
  );
}

/** The card's frame: faded once back, outlined in danger while overdue. */
function frameClass(isOpen: boolean, isOverdue: boolean | undefined): string {
  if (!isOpen) return "opacity-60";
  return isOverdue
    ? "border-l-4 border-danger-500 dark:border-danger-500"
    : "border-amber-200 dark:border-amber-900/70";
}

function BookHeading({ loan }: { loan: LoanOut }) {
  return (
    <>
      <Link to={`/book/${loan.book_id}`}>
        <h3 className="font-semibold text-sm leading-tight line-clamp-1 hover:text-accent-700 dark:hover:text-accent-300">
          {loan.book?.title}
        </h3>
      </Link>
      {/* Which volume, on its own line so a long title's clamp never hides
          it: two volumes of one title out read apart only by this (ticket 867). */}
      {loan.book?.volume && (
        <p className="text-xs font-medium">{loan.book.volume}</p>
      )}
      {loan.book?.author && (
        <p className="text-xs text-paper-600 truncate dark:text-paper-400">
          {loan.book.author}
        </p>
      )}
    </>
  );
}

/**
 * Whole phrases, not one with the borrower swapped in: German does not
 * keep the English word order, and a borrower with no account here is worth
 * saying rather than leaving to look like a member nobody recognises.
 *
 * Branching on the name rather than on `loaned_to`, which is a relationship
 * and is only populated when the caller joined it. The name is the column the
 * database constraint governs.
 */
function borrowerLine(loan: LoanOut, t: Translate): string {
  const by = loan.loaned_by?.username ?? "";
  // A patron's name only where the server sent it, which it does for an admin
  // alone: this row is read by every member who sees the book.
  if (loan.patron) {
    return t("loans.loanedToNamedPatronBy", {
      name: patronFullName(loan.patron),
      card: loan.patron.card_number,
      by,
    });
  }
  if (loan.to_patron) return t("loans.loanedToPatronBy", { by });
  return loan.loaned_to_name
    ? t("loans.loanedToExternalBy", { name: loan.loaned_to_name, by })
    : t("loans.loanedToBy", { to: loan.loaned_to?.username ?? "", by });
}

/**
 * Who lent this loan past the borrower's loan limit, where the server sent it,
 * which it does for an admin alone. The name is the trace's own user, not the
 * lender's, so it stays right whoever lent the loan.
 */
function PastTheLimit({ loan }: { loan: LoanOut }) {
  const { t } = useTranslation();
  if (loan.past_limit_by === null) return null;
  return (
    <p className="text-xs text-paper-600 mt-1 dark:text-paper-400">
      {t("loans.lentPastLimit", { by: loan.past_limit_by.username })}
    </p>
  );
}

/** The overdue badge, or the deadline still ahead of an open loan. */
function Deadline({ loan, isOpen }: { loan: LoanOut; isOpen: boolean }) {
  const { t, locale } = useTranslation();
  if (loan.is_overdue) {
    return (
      <span className="inline-block mt-1 text-xs font-medium text-danger-700 bg-danger-100 border border-danger-100 px-2 py-0.5 rounded-full dark:bg-danger-700 dark:border-danger-700 dark:text-danger-100">
        {overdueText(loan, locale, t)}
      </span>
    );
  }
  // `isOpen` rather than the column: a deadline on a book already back is
  // history, and whether it is back is `lib/loanState.ts`'s answer for every
  // branch on this card.
  if (!loan.due_at || !isOpen) return null;
  return (
    <p className="text-xs text-paper-600 mt-1 dark:text-paper-400">
      {loan.in_building
        ? t("loans.backBy", { time: hourMinute(loan.due_at, locale) })
        : t("loans.dueOn", { date: numericDate(loan.due_at, locale) })}
    </p>
  );
}

/** The pill marking a loan lent for the day in the reading room, and nothing on any other. */
function ReadingRoomMark({ loan }: { loan: LoanOut }) {
  const { t } = useTranslation();
  if (!loan.in_building) return null;
  return (
    <span className="inline-block mt-1 mr-1 text-xs font-medium text-amber-800 bg-amber-100 px-2 py-0.5 rounded-full dark:bg-amber-900/60 dark:text-amber-200">
      {t("loans.readingRoom")}
    </span>
  );
}

/**
 * Every open loan, deadline or not. Most lending here has none, so a row that
 * said only "overdue" or nothing at all left the common case with no answer
 * to the question the page is for.
 *
 * Hidden on a returned loan, which reports the date it came back instead, and
 * hidden at zero: a book lent this morning would otherwise read "Out for 0
 * days" beside today's date one line below. Zero is also what a loan read off
 * a book payload carries, because `loan_summary` fills nothing dated, so the
 * same guard keeps a defaulted field from rendering as a measurement.
 */
function TimeOut({ loan, isOpen }: { loan: LoanOut; isOpen: boolean }) {
  const { t } = useTranslation();
  const daysOut = loan.days_out;
  if (!isOpen || daysOut <= 0) return null;
  return (
    <p className="text-xs text-paper-600 mt-1 dark:text-paper-400">
      {t(daysOut === 1 ? "loans.outForOne" : "loans.outFor", { days: daysOut })}
    </p>
  );
}

/**
 * The day a closed loan ended: lost where it was declared lost, which closes
 * it with a return stamp at the same instant, so it never reads as returned.
 */
function ClosedOn({
  returnedOn,
  lostOn,
}: {
  returnedOn: string;
  lostOn: string | null;
}) {
  const { t, locale } = useTranslation();
  if (lostOn !== null) {
    return (
      <span className="ml-2 text-danger-700 dark:text-danger-300">
        {t("loans.lostOn", { date: numericDate(lostOn, locale) })}
      </span>
    );
  }
  return (
    <span className="ml-2 text-green-800 dark:text-green-400">
      {t("loans.returnedOn", { date: numericDate(returnedOn, locale) })}
    </span>
  );
}

/** The claim's pill on an open loan; a returned loan's claim is its history, not a state. */
function Claim({ loan, isOpen }: { loan: LoanOut; isOpen: boolean }) {
  if (!isOpen || loan.claimed_returned_at == null) return null;
  return <ClaimedMark claimedAt={loan.claimed_returned_at} />;
}
