import {
  BookCondition,
  OwnershipStatus,
  type BookOut,
} from "../../../api/generated/model";
import { Button } from "../../../components";
import { useTranslation } from "../../../i18n";

interface MaintenancePanelProps {
  book: BookOut;
  isSaving: boolean;
  onMarkDamaged: () => void;
  onSetOwnership: (ownership: OwnershipStatus) => void;
}

/**
 * The two markings a maintenance scan comes to make, on the copy it opened.
 *
 * Both are ordinary values the copy's own controls can set too: damaged is a
 * condition and withdrawn an ownership (ticket 26, owner Q2). They are offered
 * here, at the top, because a scan through a pile of returns makes the same
 * one or two corrections copy after copy, and the controls that set them sit
 * in two different sections further down.
 *
 * **Withdrawing a copy that is out is offered disabled here**, with the
 * reason, before the server refuses it (`set_ownership`): the desk reads only
 * owned copies, so a withdrawn copy on loan could no longer be scanned back in.
 */
export default function MaintenancePanel({
  book,
  isSaving,
  onMarkDamaged,
  onSetOwnership,
}: MaintenancePanelProps) {
  const { t } = useTranslation();
  const isDamaged = book.condition === BookCondition.damaged;
  const isWithdrawn = book.ownership === OwnershipStatus.withdrawn;
  const isOut = book.active_loan != null;

  return (
    <section
      aria-label={t("maintain.thisCopy")}
      className="rounded-xl border border-paper-200 p-3 space-y-2 dark:border-paper-700"
    >
      <div className="flex flex-wrap gap-2">
        <Button
          variant="secondary"
          size="sm"
          aria-pressed={isDamaged}
          disabled={isDamaged || isSaving}
          onClick={onMarkDamaged}
        >
          {t("maintain.markDamaged")}
        </Button>
        {isWithdrawn ? (
          <Button
            variant="secondary"
            size="sm"
            disabled={isSaving}
            onClick={() => onSetOwnership(OwnershipStatus.owned)}
          >
            {t("maintain.reinstate")}
          </Button>
        ) : (
          <Button
            variant="danger"
            size="sm"
            disabled={isOut || isSaving}
            onClick={() => onSetOwnership(OwnershipStatus.withdrawn)}
          >
            {t("maintain.markWithdrawn")}
          </Button>
        )}
      </div>
      {isOut && !isWithdrawn && (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("maintain.returnFirst")}
        </p>
      )}
    </section>
  );
}
