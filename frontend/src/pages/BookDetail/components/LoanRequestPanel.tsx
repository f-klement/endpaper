import {
  LoanRequestStatus,
  type LoanRequestOut,
} from "../../../api/generated/model";
import { useTranslation } from "../../../i18n";
import { LoanRequestRow } from "../../components";

interface LoanRequestPanelProps {
  /** Newest first, as the server lists them. */
  requests: LoanRequestOut[];
  viewerId: number;
  isAdmin: boolean;
  busyIds: ReadonlySet<number>;
  onApprove: (requestId: number) => void;
  onDecline: (requestId: number) => void;
  onCancel: (requestId: number) => void;
}

/**
 * The requests to lend this copy that still mean something on its page: every
 * pending one, and the viewer's own latest once answered, so a member who
 * asked reads the outcome where they asked. A request the viewer withdrew is
 * their own act and is not shown back to them. Used only by BookDetail.
 */
export default function LoanRequestPanel({
  requests,
  viewerId,
  isAdmin,
  busyIds,
  onApprove,
  onDecline,
  onCancel,
}: LoanRequestPanelProps) {
  const { t } = useTranslation();
  const latestOwn = requests.find(
    (request) => request.requested_by.id === viewerId,
  );
  const shown = requests.filter(
    (request) =>
      request.status === LoanRequestStatus.pending ||
      (request === latestOwn && request.status !== LoanRequestStatus.cancelled),
  );
  if (shown.length === 0) return null;

  return (
    <section className="mb-3 space-y-2" aria-label={t("loanRequests.title")}>
      {shown.map((request) => (
        <LoanRequestRow
          key={request.id}
          request={request}
          viewerId={viewerId}
          isAdmin={isAdmin}
          isBusy={busyIds.has(request.id)}
          showBook={false}
          onApprove={onApprove}
          onDecline={onDecline}
          onCancel={onCancel}
        />
      ))}
    </section>
  );
}
