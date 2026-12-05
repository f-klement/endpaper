import { Link } from "react-router-dom";

import {
  LoanRequestStatus,
  PickupState,
  type LoanRequestOut,
} from "../../api/generated/model";
import { Button } from "../../components";
import { useTranslation, type MessageKey, type Translate } from "../../i18n";
import { patronFullName } from "../types";

interface LoanRequestRowProps {
  request: LoanRequestOut;
  viewerId: number;
  /** Approving and declining are an admin's alone; the server refuses anybody else. */
  isAdmin: boolean;
  isBusy: boolean;
  /** Name the book as a link, for a list that is not on the book's own page. */
  showBook: boolean;
  onApprove: (requestId: number) => void;
  onDecline: (requestId: number) => void;
  onCancel: (requestId: number) => void;
}

/** What each state of a request reads as, for the requester and the admins alike. */
const STATUS_TEXT: Record<LoanRequestStatus, MessageKey> = {
  [LoanRequestStatus.pending]: "loanRequests.pending",
  [LoanRequestStatus.approved]: "loanRequests.approved",
  [LoanRequestStatus.declined]: "loanRequests.declined",
  [LoanRequestStatus.cancelled]: "loanRequests.cancelled",
};

/**
 * What an approved request reads as, by where the pickup it filed stands. One
 * approved before approval filed pickups names none: its loan issued at once,
 * so it reads as lent, as a collected one does.
 */
const PICKUP_TEXT: Record<PickupState, MessageKey> = {
  [PickupState.requested]: "loanRequests.beingFetched",
  [PickupState.fetching]: "loanRequests.beingFetched",
  [PickupState.ready]: "loanRequests.readyForPickup",
  [PickupState.collected]: "loanRequests.approved",
  [PickupState.cancelled]: "loanRequests.pickupCancelled",
  [PickupState.lapsed]: "loanRequests.pickupLapsed",
  [PickupState.not_found]: "loanRequests.pickupNotFound",
};

function statusOf(request: LoanRequestOut): MessageKey {
  if (request.status === LoanRequestStatus.approved && request.pickup) {
    return PICKUP_TEXT[request.pickup];
  }
  return STATUS_TEXT[request.status];
}

/**
 * Who the copy would go to: exactly one of the three is set, as on a loan.
 * A patron is named to an admin alone, so a member who asked for one reads
 * that a patron was asked for, as `loans.loanedToPatronBy` words a loan.
 */
function borrowerOf(request: LoanRequestOut, t: Translate): string {
  const name =
    request.loaned_to?.username ??
    (request.patron ? patronFullName(request.patron) : null) ??
    request.loaned_to_name;
  if (name) return t("loanRequests.for", { name });
  return request.to_patron ? t("loanRequests.forPatron") : "";
}

/**
 * One request to lend a copy on an approval shelf. Presentational, drawn by
 * the book page and the loans page, which is why it lives here.
 *
 * Only a pending request carries buttons: each answer closes it, and the
 * server refuses a second one on a closed request.
 */
export default function LoanRequestRow({
  request,
  viewerId,
  isAdmin,
  isBusy,
  showBook,
  onApprove,
  onDecline,
  onCancel,
}: LoanRequestRowProps) {
  const { t } = useTranslation();
  const isPending = request.status === LoanRequestStatus.pending;
  const isOwn = request.requested_by.id === viewerId;

  return (
    <div className="card p-3">
      {showBook && (
        <Link
          to={`/book/${request.book_id}`}
          className="block text-sm font-semibold text-paper-800 hover:underline dark:text-paper-100"
        >
          {request.book_title}
        </Link>
      )}
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("loanRequests.askedBy", { name: request.requested_by.username })}
        {" · "}
        {borrowerOf(request, t)}
      </p>
      <p
        role="status"
        className="mt-1 text-sm text-paper-700 dark:text-paper-200"
      >
        {t(statusOf(request))}
      </p>
      {isPending && (isAdmin || isOwn) && (
        <div className="mt-2 flex flex-wrap gap-2">
          {isAdmin && (
            <>
              <Button
                size="sm"
                disabled={isBusy}
                onClick={() => onApprove(request.id)}
              >
                {t("loanRequests.approve")}
              </Button>
              <Button
                size="sm"
                variant="secondary"
                disabled={isBusy}
                onClick={() => onDecline(request.id)}
              >
                {t("loanRequests.decline")}
              </Button>
            </>
          )}
          {isOwn && (
            <Button
              size="sm"
              variant="secondary"
              disabled={isBusy}
              onClick={() => onCancel(request.id)}
            >
              {t("loanRequests.cancel")}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
