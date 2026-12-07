import { useState, type ComponentType } from "react";

import { Button, ConfirmDialog } from "../../components";
import { useTranslation } from "../../i18n";
import { numericDate } from "../../lib/date";

/** What a screen lets its reader do to an open loan that went missing (ticket 844). */
export interface LoanLossActions {
  /**
   * Whether the reader may declare it lost: an admin, a station, or in a
   * household the member who lent it (`_refuse_a_declare_by` in
   * `backend/routers/loans.py`).
   */
  mayDeclare: boolean;
  /** Whether the reader may take or withdraw a claim: an admin in library mode (Q243). */
  mayClaim: boolean;
  /**
   * The box the declare dialog offers the replacement in, to change or clear:
   * an admin's in their own session, in library mode, on a patron's loan
   * (Q254). Left out elsewhere, where the computed amount is charged and
   * nothing is typed. The screen hands in `LostCharge`, which this module
   * never imports: its docstring says why.
   */
  chargeBox?: ComponentType<ChargeBoxProps>;
  isBusy: boolean;
  declareLost: (loanId: number, amount?: number | null) => void;
  claimReturned: (loanId: number) => void;
  withdrawClaim: (loanId: number) => void;
}

const PILL =
  "inline-block mt-1 mr-1 text-xs font-medium px-2 py-0.5 rounded-full";

/** The pill on a loan closed as lost. */
export function LostMark() {
  const { t } = useTranslation();
  return (
    <span
      className={`${PILL} text-danger-700 bg-danger-100 dark:bg-danger-700 dark:text-danger-100`}
    >
      {t("loans.lost")}
    </span>
  );
}

/** The pill on an open loan the borrower says came back, with the day they said so. */
export function ClaimedMark({ claimedAt }: { claimedAt: string }) {
  const { t, locale } = useTranslation();
  return (
    <span
      className={`${PILL} text-amber-800 bg-amber-100 dark:bg-amber-900/60 dark:text-amber-200`}
    >
      {t("loans.claimedOn", { date: numericDate(claimedAt, locale) })}
    </span>
  );
}

/**
 * Declare lost and Claims returned, each behind a dialog saying what it does,
 * and Withdraw the claim on a claimed loan. Nothing for a reader who may do
 * neither, so a member's list carries no button the server would refuse.
 *
 * **Withdrawing asks nothing**: it puts the loan back as it was, and a claim
 * is taken again as easily.
 */
export default function LoanLossVerbs({
  loanId,
  claimed,
  actions,
}: {
  loanId: number;
  /** Whether the loan carries a claim now. */
  claimed: boolean;
  actions: LoanLossActions;
}) {
  const { t } = useTranslation();
  const [asking, setAsking] = useState<"declare" | "claim" | null>(null);
  if (!actions.mayDeclare && !actions.mayClaim) return null;
  const close = () => setAsking(null);
  return (
    <div className="mt-2 flex flex-wrap gap-2">
      {actions.mayDeclare && (
        <Button
          size="sm"
          variant="secondary"
          disabled={actions.isBusy}
          onClick={() => setAsking("declare")}
        >
          {t("loans.declareLost")}
        </Button>
      )}
      {actions.mayClaim && (
        <ClaimButton
          claimed={claimed}
          disabled={actions.isBusy}
          onClaim={() => setAsking("claim")}
          onWithdraw={() => actions.withdrawClaim(loanId)}
        />
      )}
      {asking === "declare" && (
        <DeclareLostDialog
          loanId={loanId}
          chargeBox={actions.chargeBox}
          onDeclare={(amount) => actions.declareLost(loanId, amount)}
          onClose={close}
        />
      )}
      {asking === "claim" && (
        <ConfirmDialog
          title={t("loans.claimTitle")}
          confirmLabel={t("loans.claimReturned")}
          onConfirm={() => actions.claimReturned(loanId)}
          onClose={close}
        >
          <p>{t("loans.claimExplain")}</p>
        </ConfirmDialog>
      )}
    </div>
  );
}

function ClaimButton({
  claimed,
  disabled,
  onClaim,
  onWithdraw,
}: {
  claimed: boolean;
  disabled: boolean;
  onClaim: () => void;
  onWithdraw: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Button
      size="sm"
      variant="secondary"
      disabled={disabled}
      onClick={claimed ? onWithdraw : onClaim}
    >
      {t(claimed ? "loans.withdrawClaim" : "loans.claimReturned")}
    </Button>
  );
}

/** A box that cannot be read as an amount: the declare waits for it. */
export const UNREADABLE = "unreadable";

/**
 * The replacement the admin settled on: `undefined` for the computed one left
 * as it was, a number as typed, null for none, or a box not yet readable.
 */
export type Chosen = number | null | undefined | typeof UNREADABLE;

/** What the declare dialog hands the box the replacement is typed in. */
export interface ChargeBoxProps {
  loanId: number;
  onChange: (chosen: Chosen) => void;
}

/**
 * Declare lost, saying what it does and, for an admin who may change it, what
 * it charges.
 */
function DeclareLostDialog({
  loanId,
  chargeBox: Box,
  onDeclare,
  onClose,
}: {
  loanId: number;
  chargeBox: LoanLossActions["chargeBox"];
  onDeclare: (amount: number | null | undefined) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [chosen, setChosen] = useState<Chosen>(undefined);
  return (
    <ConfirmDialog
      title={t("loans.declareLostTitle")}
      confirmLabel={t("loans.declareLost")}
      confirmDisabled={chosen === UNREADABLE}
      onConfirm={() => {
        if (chosen !== UNREADABLE) onDeclare(chosen);
      }}
      onClose={onClose}
    >
      <p>{t("loans.declareLostExplain")}</p>
      {Box !== undefined && <Box loanId={loanId} onChange={setChosen} />}
    </ConfirmDialog>
  );
}
