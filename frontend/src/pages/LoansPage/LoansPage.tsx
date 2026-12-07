import { Link } from "react-router-dom";

import { Button, EmptyState, ErrorState } from "../../components";
import type { LoanOut, UserOut } from "../../api/generated/model";
import { useLibraryMode } from "../../app/hooks";
import {
  LoanRequestRow,
  LoanRow,
  LoanRowSkeleton,
  Page,
  type LoanLossActions,
  PageHeader,
} from "../components";
import LostCharge from "../components/LostCharge";
import { useTranslation } from "../../i18n";
import {
  useLoanRequestQueue,
  useLoans,
  type UseLoanRequestQueueResult,
  type UseLoansResult,
} from "./hooks";

/** Placeholder rows rendered while the list loads. */
const SKELETON_COUNT = 3;

interface LoansPageProps {
  currentUser: UserOut;
}

export default function LoansPage({ currentUser }: LoansPageProps) {
  const { t } = useTranslation();
  const loans = useLoans();
  const queue = useLoanRequestQueue();
  const libraryMode = useLibraryMode();

  return (
    <Page width="narrow">
      <PageHeader
        icon="handshake"
        title={t("loans.title")}
        actions={<FilterButtons loans={loans} />}
      />

      {/* Hidden while already filtered to overdue, and the reason changed with
          the destination (#102). It used to be that the nudge was asking for
          something the reader was already looking at. It is now that the two
          count different sets: this sentence counts the loans this member is
          chased about, and the filter shows every overdue loan over a book
          they can see. One screen must not carry two numbers both called
          overdue. */}
      {loans.overdueCount > 0 && !loans.overdueOnly && (
        <div className="mb-3 flex items-center justify-between gap-3 rounded-xl border border-danger-300 bg-danger-100 px-3 py-2.5 dark:border-danger-300 dark:bg-danger-700">
          <p className="text-sm text-danger-700 dark:text-danger-100">
            {t("loans.overdueBanner", { count: loans.overdueCount })}
          </p>
          {/* A link to the overdue page rather than a second spelling of the
              "Overdue only" button two lines above it (#102). The two did the
              same thing, and the page is where the delivery status is. The
              count beside it is read through the page's own rule, so the
              sentence and the screen it opens cannot disagree. */}
          <Link
            to="/loans/overdue"
            className="shrink-0 text-xs font-medium text-danger-700 underline hover:no-underline dark:text-danger-100"
          >
            {t("loans.chaseThem")}
          </Link>
        </div>
      )}

      <RequestQueue
        queue={queue}
        viewerId={currentUser.id}
        isAdmin={currentUser.is_admin}
      />

      {loans.error != null && (
        <div className="mb-3">
          <ErrorState
            error={loans.error}
            fallback={t("loans.couldNotLoad")}
            onRetry={loans.refetch}
          />
        </div>
      )}

      {loans.loss.error != null && (
        <div className="mb-3">
          <ErrorState
            error={loans.loss.error}
            fallback={t("loans.lossFailed")}
          />
        </div>
      )}

      {loans.isLoading ? (
        <LoanRowSkeleton count={SKELETON_COUNT} testId="loan-skeletons" />
      ) : loans.loans.length === 0 ? (
        <EmptyState
          icon="check"
          title={loans.showAll ? t("loans.none") : t("loans.noneActive")}
          hint={t("loans.allAccountedFor")}
        />
      ) : (
        <div className="space-y-3">
          {loans.loans.map((loan) => (
            <LoanRow
              key={loan.id}
              loan={loan}
              isReturning={loans.returningIds.has(loan.id)}
              onMarkReturned={loans.markReturned}
              loss={lossFor(loan, currentUser, libraryMode, loans)}
            />
          ))}
        </div>
      )}
    </Page>
  );
}

/**
 * The requests waiting for an admin, above the loans they would become: every
 * one for an admin to answer, and a member's own to withdraw. Drawn only
 * while one waits, so a library with no approval shelf sees nothing new.
 */
function RequestQueue({
  queue,
  viewerId,
  isAdmin,
}: {
  queue: UseLoanRequestQueueResult;
  viewerId: number;
  isAdmin: boolean;
}) {
  const { t } = useTranslation();
  if (queue.error == null && queue.requests.length === 0) return null;
  return (
    <section className="mb-4 space-y-2" aria-label={t("loanRequests.title")}>
      <h2 className="text-sm font-semibold text-paper-700 dark:text-paper-200">
        {t("loanRequests.title")}
      </h2>
      {queue.error != null && (
        <ErrorState
          error={queue.error}
          fallback={t("loanRequests.couldNotLoad")}
        />
      )}
      {queue.requests.map((request) => (
        <LoanRequestRow
          key={request.id}
          request={request}
          viewerId={viewerId}
          isAdmin={isAdmin}
          isBusy={queue.busyIds.has(request.id)}
          showBook
          onApprove={queue.approve}
          onDecline={queue.decline}
          onCancel={queue.cancel}
        />
      ))}
    </section>
  );
}

function FilterButtons({ loans }: { loans: UseLoansResult }) {
  const { t } = useTranslation();
  return (
    <>
      <Button
        variant={loans.overdueOnly ? "danger" : "secondary"}
        size="sm"
        aria-pressed={loans.overdueOnly}
        // `danger` carries no border of its own, so the pressed state
        // gets one here rather than losing the frame the others have.
        className={
          loans.overdueOnly
            ? "border border-danger-300 dark:border-danger-700"
            : ""
        }
        onClick={() => loans.setOverdueOnly(!loans.overdueOnly)}
      >
        {t("loans.overdueOnly")}
      </Button>
      <Button
        variant="secondary"
        size="sm"
        aria-pressed={loans.showAll}
        onClick={() => loans.setShowAll(!loans.showAll)}
      >
        {loans.showAll ? t("loans.activeOnly") : t("loans.showAll")}
      </Button>
    </>
  );
}

/**
 * What this reader may do to a loan that went missing, as the server allows
 * it (ticket 844): an admin declares and takes claims, the claim in library
 * mode alone (Q189); in a household the member who lent a loan declares it
 * (Q191). A station never draws this page.
 */
function lossFor(
  loan: LoanOut,
  viewer: UserOut,
  libraryMode: boolean,
  loans: UseLoansResult,
): LoanLossActions {
  const { loss } = loans;
  return {
    mayDeclare: viewer.is_admin || lentItAtHome(loan, viewer, libraryMode),
    mayClaim: viewer.is_admin && libraryMode,
    chargeBox:
      viewer.is_admin && libraryMode && loan.to_patron ? LostCharge : undefined,
    isBusy: loss.busyIds.has(loan.id),
    declareLost: loss.declareLost,
    claimReturned: loss.claimReturned,
    withdrawClaim: loss.withdrawClaim,
  };
}

function lentItAtHome(
  loan: LoanOut,
  viewer: UserOut,
  libraryMode: boolean,
): boolean {
  return !libraryMode && loan.loaned_by_user_id === viewer.id;
}
